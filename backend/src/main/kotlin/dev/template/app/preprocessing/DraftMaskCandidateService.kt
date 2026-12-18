package dev.template.app.preprocessing

import dev.template.app.job.DraftId
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.ExecutionId
import dev.template.app.job.ProcessingKind
import dev.template.app.worker.WorkerExecutionGateway
import dev.template.app.worker.WorkerExecutionOutputs
import dev.template.app.worker.WorkerExecutionSnapshot
import dev.template.app.worker.WorkerExecutionState
import dev.template.app.worker.WorkerExecutionWorkspaces
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerSubmission
import dev.template.app.worker.WorkerExecutionWorkspace
import java.nio.file.Files
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import javax.imageio.ImageIO
import tools.jackson.databind.ObjectMapper

data class MaskPoint(val x: Int, val y: Int)

data class MaskCandidatePoints(
    val includePoints: List<MaskPoint>,
    val excludePoints: List<MaskPoint> = emptyList()
) {
    init {
        require(includePoints.isNotEmpty()) { "候補推定には含める点が1つ以上必要" }
    }
}

enum class MaskCandidateState { RUNNING, SUCCEEDED, FAILED, UNKNOWN }

data class MaskCandidateSnapshot(
    val executionId: ExecutionId,
    val state: MaskCandidateState,
    val failureReason: String?,
    val hasImage: Boolean
)

sealed interface MaskCandidateSubmission {
    data class Accepted(val snapshot: MaskCandidateSnapshot) : MaskCandidateSubmission
    /** 受付が確定していない／同じDraftIdですでに追跡中。実行IDを変えて再送しない。 */
    data class ExistingOrUnknown(val snapshot: MaskCandidateSnapshot) : MaskCandidateSubmission
    data class Rejected(val reason: String) : MaskCandidateSubmission
    data object DraftNotFound : MaskCandidateSubmission
}

sealed interface MaskCandidateQuery {
    data class Found(val snapshot: MaskCandidateSnapshot) : MaskCandidateQuery
    data object NotFound : MaskCandidateQuery
}

sealed interface MaskCandidateImage {
    class Available(bytes: ByteArray) : MaskCandidateImage {
        private val snapshot = bytes.copyOf()
        val bytes: ByteArray get() = snapshot.copyOf()
    }
    data class NotReady(val snapshot: MaskCandidateSnapshot) : MaskCandidateImage
    data object NotFound : MaskCandidateImage
}

/** DraftIdを画面側のキーとし、ワーカーには同じ実行IDで受付・再照会する。 */
class DraftMaskCandidateService(
    private val drafts: DraftRepository,
    private val draftWrites: DraftWriteCoordinator,
    private val workspaces: WorkerExecutionWorkspaces,
    private val worker: WorkerExecutionGateway,
    private val mapper: ObjectMapper,
    private val nextExecutionId: () -> ExecutionId = { ExecutionId(UUID.randomUUID()) }
) {
    private val attempts = ConcurrentHashMap<Pair<DraftId, ExecutionId>, Attempt>()
    private val activeByDraft = ConcurrentHashMap<DraftId, ExecutionId>()

    fun submit(draftId: DraftId, points: MaskCandidatePoints): MaskCandidateSubmission =
        draftWrites.withDraftWriteLock(draftId) {
            val image = drafts.readInputImage(draftId) ?: return@withDraftWriteLock MaskCandidateSubmission.DraftNotFound
            activeByDraft[draftId]?.let { activeId ->
                val current = attempts[draftId to activeId]
                if (current != null) {
                    val inquiry = worker.inquire(activeId)
                    when (inquiry) {
                        is WorkerInquiry.Found -> {
                            if (inquiry.execution.state == WorkerExecutionState.RUNNING) {
                                return@withDraftWriteLock MaskCandidateSubmission.ExistingOrUnknown(view(current, inquiry.execution))
                            }
                            activeByDraft.remove(draftId, activeId)
                        }
                        is WorkerInquiry.NotFound, is WorkerInquiry.Unavailable ->
                            return@withDraftWriteLock MaskCandidateSubmission.ExistingOrUnknown(view(current, null))
                    }
                } else {
                    activeByDraft.remove(draftId, activeId)
                }
            }

            val executionId = nextExecutionId()
            val workspace = workspaces.createFromBytes(executionId, mapOf("image" to image.png))
            val attempt = Attempt(image.width, image.height, workspace)
            attempts[draftId to executionId] = attempt
            val conditions = mapOf(
                "includePoints" to mapper.writeValueAsString(points.includePoints.map { listOf(it.x, it.y) }),
                "excludePoints" to mapper.writeValueAsString(points.excludePoints.map { listOf(it.x, it.y) })
            )
            val request = workspace.request(ProcessingKind("mask_candidate"), conditions)
            when (val submission = worker.submit(request)) {
                is WorkerSubmission.Accepted -> {
                    if (submission.execution.state == WorkerExecutionState.RUNNING) activeByDraft[draftId] = executionId
                    MaskCandidateSubmission.Accepted(view(attempt, submission.execution))
                }
                is WorkerSubmission.Rejected -> {
                    attempts.remove(draftId to executionId)
                    MaskCandidateSubmission.Rejected(submission.reason)
                }
                is WorkerSubmission.AcceptanceUnknown -> {
                    activeByDraft[draftId] = executionId
                    MaskCandidateSubmission.ExistingOrUnknown(view(attempt, null))
                }
                is WorkerSubmission.AlreadyAttempted -> {
                    activeByDraft[draftId] = executionId
                    MaskCandidateSubmission.ExistingOrUnknown(view(attempt, null))
                }
            }
        }

    fun inquire(draftId: DraftId, executionId: ExecutionId): MaskCandidateQuery =
        draftWrites.withDraftWriteLock(draftId) {
            if (drafts.findById(draftId) == null) return@withDraftWriteLock MaskCandidateQuery.NotFound
            val attempt = attempts[draftId to executionId] ?: return@withDraftWriteLock MaskCandidateQuery.NotFound
            when (val inquiry = worker.inquire(executionId)) {
                is WorkerInquiry.Found -> {
                    if (inquiry.execution.state != WorkerExecutionState.RUNNING) activeByDraft.remove(draftId, executionId)
                    MaskCandidateQuery.Found(view(attempt, inquiry.execution))
                }
                is WorkerInquiry.NotFound, is WorkerInquiry.Unavailable -> {
                    // 404を未受付の証拠にせず、同じIDでのみ再照会し新規実行は起こさない。
                    MaskCandidateQuery.Found(view(attempt, null))
                }
            }
        }

    fun readImage(draftId: DraftId, executionId: ExecutionId): MaskCandidateImage =
        draftWrites.withDraftWriteLock(draftId) {
            val attempt = attempts[draftId to executionId] ?: return@withDraftWriteLock MaskCandidateImage.NotFound
            if (drafts.findById(draftId) == null) return@withDraftWriteLock MaskCandidateImage.NotFound
            val snapshot = when (val inquiry = worker.inquire(executionId)) {
                is WorkerInquiry.Found -> inquiry.execution
                is WorkerInquiry.NotFound, is WorkerInquiry.Unavailable ->
                    return@withDraftWriteLock MaskCandidateImage.NotReady(view(attempt, null))
            }
            if (snapshot.state != WorkerExecutionState.SUCCEEDED) {
                return@withDraftWriteLock MaskCandidateImage.NotReady(view(attempt, snapshot))
            }

            val outputs = WorkerExecutionOutputs.verify(snapshot, attempt.workspace)
            check(outputs.files.size == 1) { "候補推定結果は1個のPNGでなければならない" }
            val bytes = Files.readAllBytes(outputs.files.single())
            MaskPng.validate(bytes, attempt.width, attempt.height)
            val decoded = ImageIO.read(bytes.inputStream()) ?: error("候補マスクをPNGとして読み取れない")
            check(decoded.colorModel.numColorComponents == 1) { "候補マスクがグレースケールPNGではない" }
            MaskCandidateImage.Available(bytes)
        }

    private fun view(attempt: Attempt, snapshot: WorkerExecutionSnapshot?): MaskCandidateSnapshot {
        val state = when (snapshot?.state) {
            WorkerExecutionState.RUNNING -> MaskCandidateState.RUNNING
            WorkerExecutionState.SUCCEEDED -> MaskCandidateState.SUCCEEDED
            WorkerExecutionState.FAILED -> MaskCandidateState.FAILED
            null -> MaskCandidateState.UNKNOWN
        }
        return MaskCandidateSnapshot(
            attempt.workspace.executionId,
            state,
            snapshot?.failureReason,
            state == MaskCandidateState.SUCCEEDED && snapshot?.outputReferences?.isNotEmpty() == true
        )
    }

    private data class Attempt(
        val width: Int,
        val height: Int,
        val workspace: WorkerExecutionWorkspace
    )
}
