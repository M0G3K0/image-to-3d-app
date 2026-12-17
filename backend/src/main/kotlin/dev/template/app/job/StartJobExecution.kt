package dev.template.app.job

import java.util.UUID

/** 固定済みジョブ入力を使い、新しい実行IDと処理状態を記録する。 */
class StartJobExecution(
    private val jobs: JobRepository,
    private val executions: JobExecutionRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator,
    private val nextExecutionId: () -> ExecutionId = { ExecutionId(UUID.randomUUID()) }
) {
    /**
     * 指定ジョブの入力スナップショットを実行に結び付け、処理中として保存する。
     *
     * @throws NoSuchElementException 指定ジョブが存在しない場合。
     */
    fun execute(jobId: JobId, processingKind: ProcessingKind): JobExecution {
        return writes.withJobWriteLock(jobId) {
            val job = jobs.findById(jobId) ?: throw NoSuchElementException("ジョブが見つからない: $jobId")
            val execution = JobExecution.start(nextExecutionId(), job, processingKind)
            executions.saveStarted(execution)
            execution
        }
    }
}
