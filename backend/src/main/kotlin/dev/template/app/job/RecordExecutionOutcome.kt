package dev.template.app.job

import java.util.UUID

/** 実行結果の確認後に状態を確定し、成功した場合だけ利用可能な結果を追加する。 */
class RecordExecutionOutcome(
    private val executions: JobExecutionRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator,
    private val nextResultId: () -> ResultId = { ResultId(UUID.randomUUID()) }
) {
    /**
     * 保存境界が確定済みと確認した出力を、形式識別子と適用済み条件とともに登録する。
     * 出力参照の具体形式と実ファイルの確定は保存側の契約に委ねる。
     */
    fun succeed(
        executionId: ExecutionId,
        output: FinalizedOutputReference,
        outputFormatIdentifier: String? = null,
        appliedConditions: Map<String, String> = emptyMap()
    ): JobExecution {
        return withExecutionLock(executionId) { current ->
            val result = AvailableResult(
                id = nextResultId(),
                jobId = current.jobId,
                executionId = current.id,
                output = output,
                inputVersionId = current.inputVersionId,
                processingKind = current.processingKind,
                operationConditions = current.operationConditions,
                outputFormatIdentifier = outputFormatIdentifier,
                appliedConditions = appliedConditions.toMap()
            )
            val completed = current.succeed(result)
            executions.commitOutcome(current.status, completed, result)
            completed
        }
    }

    /** 当該実行の実際の失敗を記録する。過去の成功結果は置き換えない。 */
    fun fail(
        executionId: ExecutionId,
        failureReason: ExecutionFailureReason? = null
    ): JobExecution = update(executionId) { it.fail(failureReason) }

    /** ワーカー再照会で処理中を確認した当該実行を処理中へ戻す。 */
    fun confirmRunning(executionId: ExecutionId): JobExecution =
        update(executionId) { it.confirmRunning() }

    /**
     * 要求を記録した当該実行について、停止確認後に中止を確定する。
     * 要求記録がない場合や、停止前に呼び出した場合は確定しない。
     */
    fun cancelAfterStopConfirmed(executionId: ExecutionId): JobExecution =
        update(executionId) { it.cancelAfterStopConfirmed() }

    /** 結果を確認できない状態を記録する。終端状態や利用可能な結果は作らない。 */
    fun markOutcomeUnknown(executionId: ExecutionId): JobExecution =
        update(executionId) { it.markOutcomeUnknown() }

    private fun update(executionId: ExecutionId, change: (JobExecution) -> JobExecution): JobExecution =
        withExecutionLock(executionId) { current ->
            val updated = change(current)
            executions.commitOutcome(current.status, updated, result = null)
            updated
        }

    private fun <T> withExecutionLock(executionId: ExecutionId, action: (JobExecution) -> T): T {
        val initial = requireExecution(executionId)
        return writes.withJobWriteLock(initial.jobId) {
            action(requireExecution(executionId))
        }
    }

    private fun requireExecution(id: ExecutionId) =
        executions.findExecutionById(id) ?: throw NoSuchElementException("実行が見つからない: $id")
}
