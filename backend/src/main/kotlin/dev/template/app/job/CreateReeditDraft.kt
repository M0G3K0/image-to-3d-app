package dev.template.app.job

import java.io.IOException

/** 確定入力があり未終端実行のないジョブを、新しい下書きへ複製する。 */
class CreateReeditDraft(
    private val drafts: DraftRepository,
    private val writes: JobWriteCoordinator,
    private val readDisplayState: (JobId) -> JobDisplayState
) {
    fun execute(jobId: JobId): DraftRecord = writes.withJobWriteLock(jobId) {
        // 入力のコピー中に新しい処理を開始・削除できないよう、未終端実行の確認と複製を同じジョブ排他区間で行う。
        val state = try {
            readDisplayState(jobId)
        } catch (failure: IllegalStateException) {
            // 状態の矛盾や読取不能を「実行なし」と推測せず、コピーを止める。
            throw ReeditDraftUnavailable("job_execution_state_unavailable")
        }
        if (state.currentExecution != null) {
            throw ReeditDraftUnavailable("job_execution_active")
        }
        try {
            drafts.createFromJob(jobId)
        } catch (failure: NoSuchElementException) {
            // ジョブ記録はあっても確定入力のいずれかが存在しない。
            throw ReeditDraftUnavailable("source_input_unavailable")
        } catch (failure: IOException) {
            // 元画像・向き補正画像・確定マスクの実体が欠落または破損して読めない。
            throw ReeditDraftUnavailable("source_input_unavailable")
        } catch (failure: IllegalArgumentException) {
            // 入力実体の形式・寸法が不正である。
            throw ReeditDraftUnavailable("source_input_unavailable")
        }
    }
}

/** 再編集に必要な実行状態または確定入力の条件が満たされない。 */
class ReeditDraftUnavailable(val reason: String) : RuntimeException(reason)
