package dev.template.app.desktop

import dev.template.app.job.ExecutionId
import dev.template.app.job.GenerationExecutionUseCase
import dev.template.app.job.GenerationStartRejected
import dev.template.app.job.JobExecution
import dev.template.app.job.JobId
import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestBody
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController
import java.util.UUID

data class StartGenerationRequest(val executionId: String)

data class GenerationExecutionResponse(
    val executionId: String,
    val state: String,
    val resultId: String?,
    val failureReason: String?
)

data class GenerationApiError(val reason: String)

/** 選択中ジョブの初回生成を受け付け、同じ実行IDの状態を返す。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/jobs")
class GenerationExecutionController(
    private val generation: GenerationExecutionUseCase,
    private val lifecycle: DesktopAppLifecycle
) {
    @PostMapping("/{jobId}/generation")
    fun start(
        @PathVariable jobId: UUID,
        @RequestBody body: StartGenerationRequest,
        request: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(request)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        val executionId = parseExecutionId(body.executionId)
            ?: return error(HttpStatus.BAD_REQUEST, "invalid_execution_id")
        return try {
            val execution = generation.start(JobId(jobId), executionId)
            val response = execution.toResponse()
            ResponseEntity.status(if (execution.status.isTerminal) HttpStatus.OK else HttpStatus.ACCEPTED)
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .body(response)
        } catch (failure: GenerationStartRejected) {
            error(if (failure.reason == "worker_unavailable") HttpStatus.SERVICE_UNAVAILABLE else HttpStatus.CONFLICT, failure.reason)
        } catch (_: NoSuchElementException) {
            error(HttpStatus.NOT_FOUND, "job_not_found")
        } catch (_: Exception) {
            error(HttpStatus.INTERNAL_SERVER_ERROR, "generation_start_failed")
        }
    }

    @GetMapping("/{jobId}/executions/{executionId}")
    fun get(
        @PathVariable jobId: UUID,
        @PathVariable executionId: UUID
    ): ResponseEntity<Any> = try {
        ResponseEntity.ok()
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(generation.get(JobId(jobId), ExecutionId(executionId)).toResponse())
    } catch (_: NoSuchElementException) {
        error(HttpStatus.NOT_FOUND, "execution_not_found")
    } catch (_: Exception) {
        error(HttpStatus.INTERNAL_SERVER_ERROR, "execution_query_failed")
    }

    private fun parseExecutionId(value: String): ExecutionId? =
        runCatching { ExecutionId(UUID.fromString(value)) }.getOrNull()

    private fun JobExecution.toResponse() = GenerationExecutionResponse(
        executionId = id.value.toString(),
        state = status.name,
        resultId = resultId?.value?.toString(),
        failureReason = failureReason?.code
    )

    private fun sameOrigin(request: HttpServletRequest): Boolean =
        lifecycle.status()?.backendAddress?.let { request.getHeader(HttpHeaders.ORIGIN) == it } == true

    private fun error(status: HttpStatus, reason: String): ResponseEntity<Any> =
        ResponseEntity.status(status)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(GenerationApiError(reason))
}
