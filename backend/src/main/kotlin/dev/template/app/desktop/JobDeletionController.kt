package dev.template.app.desktop

import dev.template.app.job.DeleteJob
import dev.template.app.job.DeleteJobResult
import dev.template.app.job.JobId
import java.io.IOException
import java.util.UUID
import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.DeleteMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

data class JobDeletionError(val reason: String)

/** 明示削除API。削除対象の説明・確認画面は表示側が担う。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/jobs")
class JobDeletionController(
    private val deleteJob: DeleteJob,
    private val lifecycle: DesktopAppLifecycle
) {
    @DeleteMapping("/{jobId}")
    fun delete(@PathVariable jobId: UUID, request: HttpServletRequest): ResponseEntity<Any> {
        if (!sameOrigin(request)) return error(HttpStatus.FORBIDDEN, "same_origin_required")

        return try {
            when (deleteJob.execute(JobId(jobId))) {
                DeleteJobResult.DELETED -> ResponseEntity.status(HttpStatus.NO_CONTENT)
                    .header(HttpHeaders.CACHE_CONTROL, "no-store")
                    .build<Any>()
                DeleteJobResult.NOT_FOUND -> error(HttpStatus.NOT_FOUND, "job_not_found")
                DeleteJobResult.EXECUTION_NOT_CONFIRMED -> error(HttpStatus.CONFLICT, "execution_stop_unconfirmed")
            }
        } catch (_: IOException) {
            error(HttpStatus.INTERNAL_SERVER_ERROR, "job_deletion_failed")
        }
    }

    private fun sameOrigin(request: HttpServletRequest): Boolean =
        lifecycle.status()?.backendAddress?.let { request.getHeader(HttpHeaders.ORIGIN) == it } == true

    private fun error(status: HttpStatus, reason: String): ResponseEntity<Any> =
        ResponseEntity.status(status)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(JobDeletionError(reason))
}
