package dev.template.app.job

import dev.template.app.preprocessing.MaskPng
import java.util.UUID

data class ConfirmDraftMaskResult(
    val job: JobRecord,
    val created: Boolean,
    val cleanupPending: Boolean
)

/** 確定マスクをジョブ入力へ登録し、登録成功後に下書きと編集状態を取り除く。 */
class ConfirmDraftMask(
    private val drafts: DraftRepository,
    private val recordJobInput: RecordJobInput,
    private val inputAssets: JobInputAssetRepository,
    private val jobs: JobRepository,
    private val discardUnstartedJob: DiscardUnstartedJob,
    private val draftWrites: DraftWriteCoordinator,
    private val nextConfirmationJobId: () -> JobId = { JobId(UUID.randomUUID()) }
) {
    fun execute(draftId: DraftId, confirmedMaskPng: ByteArray): ConfirmDraftMaskResult =
        draftWrites.withDraftWriteLock(draftId) {
            val confirmedJobId = drafts.findConfirmedJobId(draftId)
            if (confirmedJobId != null) {
                val existingJob = jobs.findById(confirmedJobId)
                    ?: throw IllegalStateException("確定済みジョブが見つからない: $confirmedJobId")
                return@withDraftWriteLock ConfirmDraftMaskResult(
                    existingJob,
                    created = false,
                    cleanupPending = tryCleanup(draftId, confirmedJobId)
                )
            }

            val draft = drafts.findById(draftId) ?: throw NoSuchElementException("下書きが見つからない: $draftId")
            val assets = drafts.readInputAssets(draftId) ?: throw NoSuchElementException("下書き入力が見つからない: $draftId")
            MaskPng.validate(confirmedMaskPng, draft.width, draft.height, rejectEmpty = true)
            val attemptJobId = drafts.reserveConfirmationJobId(draftId, nextConfirmationJobId())
            val existingAttemptJob = jobs.findById(attemptJobId)

            // 試行IDを下書きへ先に残し、入力保存後・confirmedJobId記録前の停止でも同じジョブを再開する。
            existingAttemptJob ?: recordJobInput.execute(
                JobInput(
                    image = draft.image,
                    confirmedMask = ConfirmedMaskReference("drafts/${draftId.value}/confirmed-mask.pending.png"),
                    annotation = draft.annotation
                ),
                attemptJobId
            )
            val stored = if (inputAssets.findByJobId(attemptJobId) != null) {
                jobs.findById(attemptJobId)
                    ?: throw IllegalStateException("保存済み入力を持つジョブが見つからない: $attemptJobId")
            } else {
                try {
                    inputAssets.storeForJob(
                        attemptJobId,
                        JobInputAssets(
                            originalFile = assets.originalFile,
                            orientedImagePng = assets.orientedImagePng,
                            confirmedMaskPng = confirmedMaskPng,
                            width = assets.width,
                            height = assets.height
                        )
                    )
                } catch (failure: Throwable) {
                    try {
                        discardUnstartedJob.execute(attemptJobId)
                    } catch (cleanupFailure: Throwable) {
                        failure.addSuppressed(cleanupFailure)
                    }
                    throw failure
                }
            }

            try {
                drafts.recordConfirmedJobId(draftId, attemptJobId)
            } catch (failure: Throwable) {
                val recorded = try {
                    drafts.findConfirmedJobId(draftId)
                } catch (readFailure: Throwable) {
                    failure.addSuppressed(readFailure)
                    null
                }
                // 読込不能や別IDは未記録と同一視しない。試行IDと保存済みジョブを保持して再試行する。
                if (recorded != attemptJobId) throw failure
            }

            ConfirmDraftMaskResult(
                job = stored,
                created = existingAttemptJob == null,
                cleanupPending = tryCleanup(draftId, stored.id)
            )
        }

    /** 削除は確定成功の条件ではない。レシートを残して後続要求で再試行できる。 */
    private fun tryCleanup(draftId: DraftId, jobId: JobId): Boolean = try {
        drafts.deleteConfirmedDraft(draftId, jobId)
        false
    } catch (_: Exception) {
        true
    }
}
