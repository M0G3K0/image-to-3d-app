package dev.template.app.desktop

import dev.template.app.job.CurrentMeshVersionReadResult
import dev.template.app.job.GetCurrentMeshVersion
import dev.template.app.job.JobId
import dev.template.app.job.MeshVersionMoveResult
import dev.template.app.job.MeshVersionUndoRedo
import java.io.IOException
import java.util.UUID
import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

data class CurrentMeshVersionResponse(val currentVersionId: String?)
data class MeshVersionHistoryError(val reason: String)

/** 画面から保存済みの現在版を読み、メッシュ版履歴のundo/redo契約を呼び出す。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/jobs")
class MeshVersionHistoryController(
    private val getCurrentMeshVersion: GetCurrentMeshVersion,
    private val undoRedo: MeshVersionUndoRedo,
    private val lifecycle: DesktopAppLifecycle
) {
    @GetMapping("/{jobId}/current-version")
    fun currentVersion(@PathVariable jobId: UUID): ResponseEntity<Any> {
        val id = JobId(jobId)
        return try {
            when (val current = getCurrentMeshVersion.execute(id)) {
                CurrentMeshVersionReadResult.JobNotFound -> error(HttpStatus.NOT_FOUND, "job_not_found")
                is CurrentMeshVersionReadResult.Found -> response(
                    HttpStatus.OK,
                    CurrentMeshVersionResponse(current.versionId?.value?.toString())
                )
            }
        } catch (_: IOException) {
            error(HttpStatus.INTERNAL_SERVER_ERROR, "current_version_unreadable")
        }
    }

    @PostMapping("/{jobId}/undo")
    fun undo(@PathVariable jobId: UUID, request: HttpServletRequest): ResponseEntity<Any> =
        move(JobId(jobId), request, undoRedo::undo)

    @PostMapping("/{jobId}/redo")
    fun redo(@PathVariable jobId: UUID, request: HttpServletRequest): ResponseEntity<Any> =
        move(JobId(jobId), request, undoRedo::redo)

    private fun move(
        jobId: JobId,
        request: HttpServletRequest,
        operation: (JobId) -> MeshVersionMoveResult
    ): ResponseEntity<Any> {
        if (!sameOrigin(request)) return error(HttpStatus.FORBIDDEN, "same_origin_required")

        val current = try {
            getCurrentMeshVersion.execute(jobId)
        } catch (_: IOException) {
            return error(HttpStatus.INTERNAL_SERVER_ERROR, "current_version_unreadable")
        }
        if (current is CurrentMeshVersionReadResult.JobNotFound) {
            return error(HttpStatus.NOT_FOUND, "job_not_found")
        }

        return try {
            when (val result = operation(jobId)) {
                is MeshVersionMoveResult.Moved -> response(
                    HttpStatus.OK,
                    CurrentMeshVersionResponse(result.versionId.value.toString())
                )
                MeshVersionMoveResult.NoCurrentVersion -> error(HttpStatus.CONFLICT, "no_current_version")
                MeshVersionMoveResult.NoUndoCandidate -> error(HttpStatus.CONFLICT, "no_undo_candidate")
                MeshVersionMoveResult.NoRedoCandidate -> error(HttpStatus.CONFLICT, "no_redo_candidate")
                MeshVersionMoveResult.CurrentVersionDoesNotMatchRedoParent ->
                    error(HttpStatus.CONFLICT, "redo_parent_mismatch")
            }
        } catch (_: IOException) {
            error(HttpStatus.INTERNAL_SERVER_ERROR, "history_write_failed")
        } catch (_: NoSuchElementException) {
            error(HttpStatus.NOT_FOUND, "job_not_found")
        }
    }

    private fun sameOrigin(request: HttpServletRequest): Boolean =
        lifecycle.status()?.backendAddress?.let { request.getHeader(HttpHeaders.ORIGIN) == it } == true

    private fun response(status: HttpStatus, body: Any): ResponseEntity<Any> =
        ResponseEntity.status(status)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(body)

    private fun error(status: HttpStatus, reason: String): ResponseEntity<Any> =
        response(status, MeshVersionHistoryError(reason))
}
