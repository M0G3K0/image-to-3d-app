package dev.template.app.worker

import dev.template.app.job.ExecutionId
import dev.template.app.job.ProcessingKind
import java.net.URI
import java.net.URLEncoder
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.charset.StandardCharsets
import java.time.Duration
import java.util.HexFormat
import java.util.concurrent.ConcurrentHashMap
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

enum class WorkerExecutionState { RUNNING, SUCCEEDED, FAILED }

data class WorkerExecutionRequest(
    val executionId: ExecutionId,
    val processingKind: ProcessingKind,
    val inputReferences: Map<String, String> = emptyMap(),
    val operationConditions: Map<String, String> = emptyMap()
)

data class WorkerExecutionSnapshot(val executionId: ExecutionId, val state: WorkerExecutionState)

sealed interface WorkerSubmission {
    data class Accepted(val execution: WorkerExecutionSnapshot) : WorkerSubmission
    data class Rejected(val reason: String) : WorkerSubmission
    data class AcceptanceUnknown(val executionId: ExecutionId) : WorkerSubmission
    data class AlreadyAttempted(val executionId: ExecutionId) : WorkerSubmission
}

sealed interface WorkerInquiry {
    data class Found(val execution: WorkerExecutionSnapshot) : WorkerInquiry
    /** Current worker process has no record. This does not prove the request was never accepted. */
    data class NotFound(val executionId: ExecutionId) : WorkerInquiry
    data class Unavailable(val executionId: ExecutionId) : WorkerInquiry
}

/**
 * Talks to the authenticated worker execution API.
 * A submit attempt is made at most once per execution ID for this backend process.
 * After a lost response, callers can only query the same ID; this client never
 * guesses that the worker did not accept a request and never replays the POST.
 */
class WorkerExecutionClient(
    private val port: Int,
    secret: ByteArray,
    private val timeout: Duration = Duration.ofSeconds(3),
    private val mapper: ObjectMapper = jacksonObjectMapper()
) : AutoCloseable {
    private val secret = secret.copyOf()
    private val client = HttpClient.newBuilder().connectTimeout(timeout).build()
    private val attemptedIds = ConcurrentHashMap.newKeySet<ExecutionId>()

    init {
        require(port in 1..65535) { "Invalid worker port" }
        require(secret.size == 32) { "Worker secret must be 32 bytes" }
    }

    fun submit(request: WorkerExecutionRequest): WorkerSubmission {
        val body = try {
            mapper.writeValueAsString(
                WorkerRequestBody(
                    executionId = request.executionId.value.toString(),
                    processingKind = request.processingKind.value,
                    inputReferences = request.inputReferences.toMap(),
                    operationConditions = request.operationConditions.toMap()
                )
            )
        } catch (_: Exception) {
            return WorkerSubmission.Rejected("invalid_request")
        }
        if (!attemptedIds.add(request.executionId)) {
            return WorkerSubmission.AlreadyAttempted(request.executionId)
        }

        val httpRequest = requestBuilder("/executions")
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString(body, StandardCharsets.UTF_8))
            .build()
        val response = try {
            client.send(httpRequest, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8))
        } catch (e: Exception) {
            if (e is InterruptedException) Thread.currentThread().interrupt()
            return WorkerSubmission.AcceptanceUnknown(request.executionId)
        }

        return when (response.statusCode()) {
            200, 202 -> parseSnapshot(response.body(), request.executionId)?.let(WorkerSubmission::Accepted)
                ?: WorkerSubmission.AcceptanceUnknown(request.executionId)
            in 400..499 -> WorkerSubmission.Rejected(parseReason(response.body()) ?: "worker_rejected")
            else -> WorkerSubmission.AcceptanceUnknown(request.executionId)
        }
    }

    fun inquire(executionId: ExecutionId): WorkerInquiry {
        val encodedId = URLEncoder.encode(executionId.value.toString(), StandardCharsets.UTF_8)
        val request = requestBuilder("/executions/$encodedId").GET().build()
        val response = try {
            client.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8))
        } catch (e: Exception) {
            if (e is InterruptedException) Thread.currentThread().interrupt()
            return WorkerInquiry.Unavailable(executionId)
        }
        return when (response.statusCode()) {
            200 -> parseSnapshot(response.body(), executionId)?.let(WorkerInquiry::Found)
                ?: WorkerInquiry.Unavailable(executionId)
            404 -> WorkerInquiry.NotFound(executionId)
            else -> WorkerInquiry.Unavailable(executionId)
        }
    }

    private fun requestBuilder(path: String) = HttpRequest.newBuilder(URI("http://127.0.0.1:$port$path"))
        .timeout(timeout)
        .header("X-Contract-Version", WorkerConnection.VERSION)
        .header("X-Worker-Token", HexFormat.of().formatHex(secret))

    private fun parseSnapshot(body: String, expectedId: ExecutionId): WorkerExecutionSnapshot? = runCatching {
        val node = mapper.readTree(body)
        val actualId = ExecutionId(java.util.UUID.fromString(node.path("executionId").asString()))
        if (actualId != expectedId) return null
        WorkerExecutionSnapshot(
            executionId = actualId,
            state = WorkerExecutionState.valueOf(node.path("status").asString())
        )
    }.getOrNull()

    private fun parseReason(body: String): String? = runCatching {
        mapper.readTree(body).path("reason").asString().takeIf { it.isNotBlank() }
    }.getOrNull()

    override fun close() {
        secret.fill(0)
    }

    private data class WorkerRequestBody(
        val executionId: String,
        val processingKind: String,
        val inputReferences: Map<String, String>,
        val operationConditions: Map<String, String>
    )
}
