package dev.template.app.worker

import dev.template.app.job.ExecutionId
import dev.template.app.job.ProcessingKind
import java.net.URI
import java.net.URLEncoder
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.time.Duration
import java.util.HexFormat
import java.util.concurrent.ConcurrentHashMap
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

enum class WorkerExecutionState { RUNNING, SUCCEEDED, FAILED }

data class WorkerExecutionRequest(
    val executionId: ExecutionId,
    val processingKind: ProcessingKind,
    val workspaceDirectory: Path,
    val inputReferences: Map<String, String> = emptyMap(),
    val operationConditions: Map<String, String> = emptyMap()
) {
    init {
        require(workspaceDirectory.isAbsolute) { "ワーカー作業領域は絶対パスで指定する" }
        require(workspaceDirectory.fileName.toString() == executionId.value.toString()) {
            "ワーカー作業領域は実行IDごとに分離する"
        }
        val directory = workspaceDirectory.toAbsolutePath().normalize()
        require(directory.parent?.fileName?.toString() == "workspaces") {
            "ワーカー作業領域はアプリ管理領域のworkspaces/直下に置く"
        }
        val inputsDirectory = directory.resolve("inputs")
        val outputsDirectory = directory.resolve("outputs")
        require(
            !Files.isSymbolicLink(directory) &&
                !Files.isSymbolicLink(inputsDirectory) &&
                !Files.isSymbolicLink(outputsDirectory) &&
                Files.isDirectory(inputsDirectory, NOFOLLOW_LINKS) &&
                Files.isDirectory(outputsDirectory, NOFOLLOW_LINKS)
        ) { "ワーカー作業領域のinputs/とoutputs/が通常フォルダでない" }
        require(inputReferences.values.all { it.matches(Regex("inputs/[A-Za-z0-9][A-Za-z0-9._-]{0,127}")) }) {
            "ワーカー入力参照はinputs直下の相対ファイル名に限る"
        }
        require(inputReferences.values.all { reference ->
            val file = inputsDirectory.resolve(reference.substringAfter('/')).normalize()
            file.parent == inputsDirectory && !Files.isSymbolicLink(file) && Files.isRegularFile(file, NOFOLLOW_LINKS)
        }) { "ワーカー入力参照が作業領域内の通常ファイルでない" }
    }
}

data class WorkerExecutionSnapshot(
    val executionId: ExecutionId,
    val state: WorkerExecutionState,
    val outputReferences: List<String> = emptyList(),
    val outputFormatIdentifier: String? = null,
    val appliedConditions: Map<String, String> = emptyMap(),
    val failureReason: String? = null
)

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

/** Backendからワーカーへの受付・同じ実行IDの再照会境界。 */
interface WorkerExecutionGateway {
    fun submit(request: WorkerExecutionRequest): WorkerSubmission
    fun inquire(executionId: ExecutionId): WorkerInquiry
}

enum class WorkerShutdownRequestResult {
    ACCEPTED,
    NOT_CONFIRMED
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
) : AutoCloseable, WorkerExecutionGateway {
    private val secret = secret.copyOf()
    private val client = HttpClient.newBuilder().connectTimeout(timeout).build()
    private val attemptedIds = ConcurrentHashMap.newKeySet<ExecutionId>()

    init {
        require(port in 1..65535) { "Invalid worker port" }
        require(secret.size == 32) { "Worker secret must be 32 bytes" }
    }

    override fun submit(request: WorkerExecutionRequest): WorkerSubmission {
        val body = try {
            mapper.writeValueAsString(
                WorkerRequestBody(
                    executionId = request.executionId.value.toString(),
                    processingKind = request.processingKind.value,
                    inputReferences = request.inputReferences.toMap(),
                    operationConditions = request.operationConditions.toMap(),
                    workspaceDirectory = request.workspaceDirectory.toAbsolutePath().normalize().toString()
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

    override fun inquire(executionId: ExecutionId): WorkerInquiry {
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

    /** Authenticated request to the worker. Acceptance is not a stop confirmation. */
    fun requestShutdown(): WorkerShutdownRequestResult {
        val request = requestBuilder("/shutdown")
            .POST(HttpRequest.BodyPublishers.noBody())
            .build()
        val response = try {
            client.send(request, HttpResponse.BodyHandlers.discarding())
        } catch (e: Exception) {
            if (e is InterruptedException) Thread.currentThread().interrupt()
            return WorkerShutdownRequestResult.NOT_CONFIRMED
        }
        return if (response.statusCode() == 202) {
            WorkerShutdownRequestResult.ACCEPTED
        } else {
            WorkerShutdownRequestResult.NOT_CONFIRMED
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
        val referencesNode = node.path("outputReferences")
        if (!referencesNode.isArray) return null
        val outputReferences = mutableListOf<String>()
        for (index in 0 until referencesNode.size()) {
            val reference = referencesNode.get(index)
            if (!reference.isTextual) return null
            outputReferences += reference.asString()
        }
        val formatNode = node.get("outputFormatIdentifier")
        if (formatNode == null) return null
        val outputFormatIdentifier = when {
            formatNode.isNull -> null
            formatNode.isTextual && formatNode.asString().isNotBlank() -> formatNode.asString()
            else -> return null
        }
        val conditionsNode = node.path("appliedConditions")
        if (!conditionsNode.isObject) return null
        val appliedConditions = linkedMapOf<String, String>()
        for (field in conditionsNode.properties()) {
            if (!field.value.isTextual) return null
            appliedConditions[field.key] = field.value.asString()
        }
        val state = WorkerExecutionState.valueOf(node.path("status").asString())
        val failureReasonNode = node.get("failureReason") ?: return null
        val failureReason = when {
            failureReasonNode.isNull -> null
            failureReasonNode.isTextual && failureReasonNode.asString().matches(Regex("[a-z][a-z0-9_]*")) -> failureReasonNode.asString()
            else -> return null
        }
        if (failureReason != null && state != WorkerExecutionState.FAILED) return null
        WorkerExecutionSnapshot(
            executionId = actualId,
            state = state,
            outputReferences = outputReferences,
            outputFormatIdentifier = outputFormatIdentifier,
            appliedConditions = appliedConditions,
            failureReason = failureReason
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
        val operationConditions: Map<String, String>,
        val workspaceDirectory: String
    )
}
