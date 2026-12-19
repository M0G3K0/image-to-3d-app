package dev.template.app.job

/** ジョブ削除の結果。停止未確認の実行がある場合は削除せず、呼び出し元に理由を返す。 */
enum class DeleteJobResult {
    DELETED,
    NOT_FOUND,
    EXECUTION_NOT_CONFIRMED
}

/** 終端状態を確認したジョブだけを、同一ジョブの保存・実行・書き出しと直列化して削除する。 */
class DeleteJob(
    private val jobs: JobRepository,
    private val executions: JobExecutionRepository,
    private val deletion: JobDeletionRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator
) {
    fun execute(jobId: JobId): DeleteJobResult = writes.withJobWriteLock(jobId) {
        if (jobs.findById(jobId) == null) return@withJobWriteLock DeleteJobResult.NOT_FOUND

        // RUNNING、OUTCOME_UNKNOWN、UNTRACKABLE は停止・結果の事実が確定していない。
        // 強制削除やキャンセルはせず、終端状態になった後に利用者が再試行する。
        if (executions.findExecutionsByJobId(jobId).any { !it.status.isTerminal }) {
            return@withJobWriteLock DeleteJobResult.EXECUTION_NOT_CONFIRMED
        }

        if (deletion.deleteJobData(jobId)) DeleteJobResult.DELETED else DeleteJobResult.NOT_FOUND
    }
}
