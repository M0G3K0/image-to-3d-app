package dev.template.app.job

/** キャンセル要求を出した事実を記録する。ワーカーへの要求送信や停止処理は担わない。 */
class RecordExecutionCancellationRequest(
    private val executions: JobExecutionRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator
) {
    /**
     * 指定実行にキャンセル要求中の印を記録する。
     * 呼び出し側は、実際に要求を出した後に呼び出す。
     *
     * @throws NoSuchElementException 指定実行が存在しない場合。
     * @throws IllegalStateException 実行が既に終端状態の場合。
     */
    fun execute(executionId: ExecutionId): JobExecution {
        val initial = executions.findExecutionById(executionId)
            ?: throw NoSuchElementException("実行が見つからない: $executionId")
        return writes.withJobWriteLock(initial.jobId) {
            val current = executions.findExecutionById(executionId)
                ?: throw NoSuchElementException("実行が見つからない: $executionId")
            val requested = current.markCancellationRequested()
            if (requested != current) {
                executions.commitOutcome(current.status, requested, result = null)
            }
            requested
        }
    }
}
