package dev.template.app.job

import java.util.UUID

/** 固定済みジョブ入力を使い、新しい実行IDと処理状態を記録する。 */
class StartJobExecution(
    private val jobs: JobRepository,
    private val executions: JobExecutionRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator,
    private val meshVersionUndoRedo: MeshVersionUndoRedo? = null,
    private val nextExecutionId: () -> ExecutionId = { ExecutionId(UUID.randomUUID()) }
) {
    /**
     * 指定ジョブの入力スナップショットを実行に結び付け、処理中として保存する。
     *
     * @param inputVersionId 処理の入力にする既存版。初回生成など親版がない場合はnull。
     * @param operationConditions 実行開始時に固定する操作条件。
     * @throws NoSuchElementException 指定ジョブが存在しない場合。
     */
    fun execute(
        jobId: JobId,
        processingKind: ProcessingKind,
        inputVersionId: ResultId?,
        operationConditions: Map<String, String> = emptyMap(),
        requestedExecutionId: ExecutionId? = null
    ): JobExecution {
        return writes.withJobWriteLock(jobId) {
            val job = jobs.findById(jobId) ?: throw NoSuchElementException("ジョブが見つからない: $jobId")
            val execution = JobExecution.start(
                requestedExecutionId ?: nextExecutionId(),
                job,
                processingKind,
                inputVersionId,
                operationConditions
            )
            executions.saveStarted(execution)
            // メッシュ版を入力にする実行は編集操作として扱う。初回生成など親版のない実行では候補を変えない。
            if (inputVersionId != null) meshVersionUndoRedo?.clearAfterEditingStartedUnderWriteLock(jobId)
            execution
        }
    }
}
