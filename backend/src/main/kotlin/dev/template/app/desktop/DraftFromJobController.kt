package dev.template.app.desktop

import dev.template.app.job.CreateReeditDraft
import dev.template.app.job.JobId
import dev.template.app.job.ReeditDraftUnavailable
import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController
import java.util.UUID

/** 確定入力があり未終端実行のないジョブから、再編集用の独立した下書きを作成する。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/drafts")
class DraftFromJobController(
    private val createReeditDraft: CreateReeditDraft,
    private val lifecycle: DesktopAppLifecycle
) {
    @PostMapping("/from-job/{jobId}")
    fun createFromJob(
        @PathVariable jobId: UUID,
        servletRequest: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(servletRequest)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        return try {
            val draft = createReeditDraft.execute(JobId(jobId))
            ResponseEntity.status(HttpStatus.CREATED)
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .body(
                    DraftImageCreatedResponse(
                        draftId = draft.id.value.toString(),
                        width = draft.width,
                        height = draft.height,
                        inputImageUrl = "/api/drafts/${draft.id.value}/input-image"
                    )
                )
        } catch (failure: ReeditDraftUnavailable) {
            error(HttpStatus.CONFLICT, failure.reason)
        } catch (failure: NoSuchElementException) {
            error(HttpStatus.NOT_FOUND, "job_not_found")
        }
    }

    private fun sameOrigin(request: HttpServletRequest): Boolean =
        lifecycle.status()?.backendAddress?.let { request.getHeader(HttpHeaders.ORIGIN) == it } == true

    private fun error(status: HttpStatus, reason: String): ResponseEntity<Any> =
        ResponseEntity.status(status)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(MaskApiError(reason))
}
