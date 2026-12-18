package dev.template.app.job

import dev.template.app.preprocessing.MaskPng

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
    private val draftWrites: DraftWriteCoordinator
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

            // RecordJobInput は入力選択を記録し、保存層は直後に実体の独立コピーで参照を置き換える。
            val job = recordJobInput.execute(
                JobInput(
                    image = draft.image,
                    confirmedMask = ConfirmedMaskReference("drafts/${draftId.value}/confirmed-mask.pending.png"),
                    annotation = null
                )
            )
            val stored = try {
                inputAssets.storeForJob(
                    job.id,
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
                    discardUnstartedJob.execute(job.id)
                } catch (cleanupFailure: Throwable) {
                    failure.addSuppressed(cleanupFailure)
                }
                throw failure
            }

            try {
                drafts.recordConfirmedJobId(draftId, stored.id)
            } catch (failure: Throwable) {
                val recorded = try {
                    drafts.findConfirmedJobId(draftId) == stored.id
                } catch (readFailure: Throwable) {
                    failure.addSuppressed(readFailure)
                    false
                }
                if (!recorded) {
                    try {
                        discardUnstartedJob.execute(stored.id)
                    } catch (cleanupFailure: Throwable) {
                        failure.addSuppressed(cleanupFailure)
                    }
                    throw failure
                }
            }

            ConfirmDraftMaskResult(
                stored,
                created = true,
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
