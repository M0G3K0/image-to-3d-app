package dev.template.app.desktop

import dev.template.app.job.ConfirmDraftMask
import dev.template.app.job.DraftId
import dev.template.app.job.DraftMaskStateRepository
import dev.template.app.job.DraftMaskStateRestoreResult
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.ExecutionId
import dev.template.app.preprocessing.DraftMaskCandidateService
import dev.template.app.preprocessing.MaskCandidateImage
import dev.template.app.preprocessing.MaskCandidateQuery
import dev.template.app.preprocessing.MaskCandidateSnapshot
import dev.template.app.preprocessing.MaskCandidateState
import dev.template.app.preprocessing.MaskCandidateSubmission
import dev.template.app.preprocessing.MaskCandidatePoints
import dev.template.app.preprocessing.MaskPoint
import dev.template.app.preprocessing.MaskPng
import java.util.UUID
import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.MediaType
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.PutMapping
import org.springframework.web.bind.annotation.RequestBody
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

data class MaskCandidateRequestBody(
    val includePoints: List<List<Int>>,
    val excludePoints: List<List<Int>> = emptyList()
)

data class MaskCandidateResponse(
    val executionId: String,
    val state: String,
    val failureReason: String?,
    val candidateImageUrl: String?
)

data class MaskApiError(val reason: String)
data class ConfirmDraftResponse(val jobId: String, val cleanupPending: Boolean)
data class DraftConfirmationResponse(val state: String, val jobId: String?)
data class DraftAnnotationRequest(val annotation: String? = null)
data class DraftAnnotationResponse(val annotation: String?)

/** 下書き単位のマスク編集API。画面操作や表示は扱わない。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/drafts")
class DraftMaskEditingController(
    private val drafts: DraftRepository,
    private val draftWrites: DraftWriteCoordinator,
    private val maskStates: DraftMaskStateRepository,
    private val candidates: DraftMaskCandidateService,
    private val confirmDraftMask: ConfirmDraftMask,
    private val lifecycle: DesktopAppLifecycle
) {
    @GetMapping("/{draftId}/confirmation")
    fun confirmation(@PathVariable draftId: UUID): ResponseEntity<DraftConfirmationResponse> {
        val confirmedJobId = drafts.findConfirmedJobId(DraftId(draftId))
        val response = if (confirmedJobId == null) {
            DraftConfirmationResponse(state = "unconfirmed", jobId = null)
        } else {
            DraftConfirmationResponse(state = "confirmed", jobId = confirmedJobId.value.toString())
        }
        return ResponseEntity.ok()
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(response)
    }

    @GetMapping("/{draftId}/annotation")
    fun readAnnotation(@PathVariable draftId: UUID): ResponseEntity<Any> {
        val draft = drafts.findById(DraftId(draftId)) ?: return error(HttpStatus.NOT_FOUND, "draft_not_found")
        return ResponseEntity.ok()
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(DraftAnnotationResponse(draft.annotation))
    }

    @PutMapping("/{draftId}/annotation", consumes = [MediaType.APPLICATION_JSON_VALUE])
    fun saveAnnotation(
        @PathVariable draftId: UUID,
        @RequestBody request: DraftAnnotationRequest,
        servletRequest: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(servletRequest)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        return try {
            val updated = drafts.updateAnnotation(DraftId(draftId), request.annotation)
            ResponseEntity.ok()
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .body(DraftAnnotationResponse(updated.annotation))
        } catch (_: NoSuchElementException) {
            error(HttpStatus.NOT_FOUND, "draft_not_found")
        } catch (_: IllegalArgumentException) {
            error(HttpStatus.BAD_REQUEST, "invalid_annotation")
        }
    }

    @PostMapping("/{draftId}/mask-candidates", consumes = [MediaType.APPLICATION_JSON_VALUE])
    fun submitCandidate(
        @PathVariable draftId: UUID,
        @RequestBody request: MaskCandidateRequestBody,
        servletRequest: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(servletRequest)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        val points = try {
            MaskCandidatePoints(request.includePoints.toPoints(), request.excludePoints.toPoints())
        } catch (failure: IllegalArgumentException) {
            return error(HttpStatus.BAD_REQUEST, "invalid_points")
        }
        return when (val result = candidates.submit(DraftId(draftId), points)) {
            is MaskCandidateSubmission.Accepted -> ResponseEntity.accepted().body(result.snapshot.toResponse(draftId))
            is MaskCandidateSubmission.ExistingOrUnknown -> ResponseEntity.status(HttpStatus.CONFLICT)
                .body(result.snapshot.toResponse(draftId))
            is MaskCandidateSubmission.Rejected -> when (result.reason) {
                "busy" -> error(HttpStatus.CONFLICT, "worker_busy")
                "worker_unavailable" -> error(HttpStatus.SERVICE_UNAVAILABLE, "worker_unavailable")
                else -> error(HttpStatus.UNPROCESSABLE_CONTENT, result.reason)
            }
            MaskCandidateSubmission.DraftNotFound -> error(HttpStatus.NOT_FOUND, "draft_not_found")
        }
    }

    @GetMapping("/{draftId}/mask-candidates/{executionId}")
    fun inquireCandidate(
        @PathVariable draftId: UUID,
        @PathVariable executionId: UUID
    ): ResponseEntity<Any> = when (val result = candidates.inquire(DraftId(draftId), ExecutionId(executionId))) {
        is MaskCandidateQuery.Found -> ResponseEntity.ok(result.snapshot.toResponse(draftId))
        MaskCandidateQuery.NotFound -> error(HttpStatus.NOT_FOUND, "candidate_not_found")
    }

    @GetMapping("/{draftId}/mask-candidates/{executionId}/image")
    fun candidateImage(
        @PathVariable draftId: UUID,
        @PathVariable executionId: UUID
    ): ResponseEntity<Any> = when (val result = candidates.readImage(DraftId(draftId), ExecutionId(executionId))) {
        is MaskCandidateImage.Available -> ResponseEntity.ok()
            .contentType(MediaType.IMAGE_PNG)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(result.bytes)
        is MaskCandidateImage.NotReady -> ResponseEntity.status(HttpStatus.ACCEPTED).body(result.snapshot.toResponse(draftId))
        MaskCandidateImage.NotFound -> error(HttpStatus.NOT_FOUND, "candidate_not_found")
    }

    @PutMapping("/{draftId}/mask-state", consumes = [MediaType.IMAGE_PNG_VALUE])
    fun saveMaskState(
        @PathVariable draftId: UUID,
        @RequestBody bytes: ByteArray,
        servletRequest: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(servletRequest)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        return draftWrites.withDraftWriteLock(DraftId(draftId)) {
            val record = drafts.findById(DraftId(draftId)) ?: return@withDraftWriteLock error(HttpStatus.NOT_FOUND, "draft_not_found")
            try {
                MaskPng.validate(bytes, record.width, record.height)
                maskStates.saveDraftMaskState(DraftId(draftId), bytes)
                ResponseEntity.noContent().build()
            } catch (failure: IllegalArgumentException) {
                error(HttpStatus.BAD_REQUEST, "invalid_mask_png")
            } catch (failure: NoSuchElementException) {
                error(HttpStatus.NOT_FOUND, "draft_not_found")
            }
        }
    }

    @GetMapping("/{draftId}/mask-state")
    fun restoreMaskState(@PathVariable draftId: UUID): ResponseEntity<ByteArray> =
        draftWrites.withDraftWriteLock(DraftId(draftId)) {
            if (drafts.findById(DraftId(draftId)) == null) return@withDraftWriteLock ResponseEntity.notFound().build()
            when (val state = maskStates.restoreDraftMaskState(DraftId(draftId))) {
                is DraftMaskStateRestoreResult.Restored -> ResponseEntity.ok()
                    .contentType(MediaType.IMAGE_PNG)
                    .header(HttpHeaders.CACHE_CONTROL, "no-store")
                    .header("X-Draft-Mask-State", "restored")
                    .header("X-Unsaved-Edits-May-Have-Been-Lost", state.unsavedEditsMayHaveBeenLost.toString())
                    .body(state.bytes)
                DraftMaskStateRestoreResult.NoSavedState -> {
                    val confirmedMask = drafts.readConfirmedMask(DraftId(draftId))
                    if (confirmedMask == null) {
                        ResponseEntity.noContent()
                            .header(HttpHeaders.CACHE_CONTROL, "no-store")
                            .header("X-Draft-Mask-State", "no_saved_state")
                            .build()
                    } else {
                        ResponseEntity.ok()
                            .contentType(MediaType.IMAGE_PNG)
                            .header(HttpHeaders.CACHE_CONTROL, "no-store")
                            .header("X-Draft-Mask-State", "confirmed_copy")
                            .body(confirmedMask)
                    }
                }
                DraftMaskStateRestoreResult.Unrestorable -> ResponseEntity.status(HttpStatus.CONFLICT)
                    .header("X-Draft-Mask-State", "unrestorable")
                    .build()
            }
        }

    @PostMapping("/{draftId}/confirm", consumes = [MediaType.IMAGE_PNG_VALUE])
    fun confirm(
        @PathVariable draftId: UUID,
        @RequestBody confirmedMaskPng: ByteArray,
        servletRequest: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(servletRequest)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        return try {
            val result = confirmDraftMask.execute(DraftId(draftId), confirmedMaskPng)
            val status = if (result.created) HttpStatus.CREATED else HttpStatus.OK
            ResponseEntity.status(status).body(
                ConfirmDraftResponse(result.job.id.value.toString(), result.cleanupPending)
            )
        } catch (failure: NoSuchElementException) {
            error(HttpStatus.NOT_FOUND, "draft_not_found")
        } catch (failure: IllegalArgumentException) {
            error(HttpStatus.BAD_REQUEST, "invalid_or_empty_mask")
        }
    }

    private fun sameOrigin(request: HttpServletRequest): Boolean =
        lifecycle.status()?.backendAddress?.let { request.getHeader(HttpHeaders.ORIGIN) == it } == true

    private fun error(status: HttpStatus, reason: String): ResponseEntity<Any> =
        ResponseEntity.status(status).body(MaskApiError(reason))

    private fun List<List<Int>>.toPoints(): List<MaskPoint> = map { point ->
        require(point.size == 2) { "座標は[x,y]の2値である必要がある" }
        MaskPoint(point[0], point[1])
    }

    private fun MaskCandidateSnapshot.toResponse(draftId: UUID) = MaskCandidateResponse(
        executionId = executionId.value.toString(),
        state = when (state) {
            MaskCandidateState.RUNNING -> "running"
            MaskCandidateState.SUCCEEDED -> "succeeded"
            MaskCandidateState.FAILED -> "failed"
            MaskCandidateState.UNKNOWN -> "unknown"
        },
        failureReason = failureReason,
        candidateImageUrl = if (hasImage) "/api/drafts/$draftId/mask-candidates/${executionId.value}/image" else null
    )
}
