package dev.template.app.job

/** 保存済みのジョブ単位で起動時照合に必要な記録を返す。実装はメタデータを修復・削除しない。 */
interface StartupSavedStateRepository {
    fun readStartupSnapshot(): StartupSavedStateSnapshot
}

data class StartupSavedStateSnapshot(
    val readableJobs: List<StartupStoredJob>,
    val findings: List<StartupStorageFinding>
)

data class StartupStoredJob(
    val id: JobId,
    val executions: List<JobExecution>
)

sealed interface StartupStorageFinding {
    val relativePath: String

    data class UnregisteredFile(override val relativePath: String) : StartupStorageFinding
    data class UnreadableJob(override val relativePath: String) : StartupStorageFinding
    data class UnreadableStorageRoot(override val relativePath: String) : StartupStorageFinding
    data class ReconciliationWriteFailure(override val relativePath: String) : StartupStorageFinding
}

/** ワーカーへ問い合わせた結果。問い合わせ方式や再照会回数はワーカー境界が担う。 */
enum class WorkerExecutionInquiry {
    RUNNING,
    PROCESSING_FAILED,
    STOPPED,
    CONFIRMATION_UNKNOWN,
    UNTRACKABLE
}

fun interface WorkerExecutionStatusReader {
    fun read(executionId: ExecutionId): WorkerExecutionInquiry
}

data class StartupExecutionReconciliation(
    val executionId: ExecutionId,
    val inquiry: WorkerExecutionInquiry,
    val status: ExecutionStatus?
)

data class StartupReconciliationReport(
    val readableJobCount: Int,
    val findings: List<StartupStorageFinding>,
    val executions: List<StartupExecutionReconciliation>
)

/** 起動時に保存記録を照合する。未知の状態・破損・未登録データは保持し、推測で修復しない。 */
class ReconcileSavedStateOnStartup(
    private val savedState: StartupSavedStateRepository,
    private val executions: JobExecutionRepository,
    private val workerStatus: WorkerExecutionStatusReader,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator
) {
    fun execute(): StartupReconciliationReport {
        val snapshot = savedState.readStartupSnapshot()
        val findings = snapshot.findings.toMutableList()
        val executionReports = mutableListOf<StartupExecutionReconciliation>()
        snapshot.readableJobs.forEach { job ->
            job.executions.filterNot { it.status.isTerminal }.forEach { stored ->
                val result = reconcileExecution(job.id, stored.id)
                executionReports += result.first
                result.second?.let(findings::add)
            }
        }
        return StartupReconciliationReport(
            readableJobCount = snapshot.readableJobs.size,
            findings = findings,
            executions = executionReports
        )
    }

    private fun reconcileExecution(
        jobId: JobId,
        executionId: ExecutionId
    ): Pair<StartupExecutionReconciliation, StartupStorageFinding.ReconciliationWriteFailure?> {
        val inquiry = try {
            workerStatus.read(executionId)
        } catch (_: Exception) {
            // 一時的な照会失敗は事実未確定として保留し、アプリ起動を妨げない。
            WorkerExecutionInquiry.CONFIRMATION_UNKNOWN
        }

        return try {
            val updated = writes.withJobWriteLock(jobId) {
                val current = executions.findExecutionsByJobId(jobId)
                    .singleOrNull { it.id == executionId } ?: return@withJobWriteLock null
                if (current.jobId != jobId || current.status.isTerminal) return@withJobWriteLock current

                val next = when (inquiry) {
                    WorkerExecutionInquiry.RUNNING -> current.confirmRunning()
                    WorkerExecutionInquiry.PROCESSING_FAILED -> current.fail()
                    WorkerExecutionInquiry.STOPPED -> if (current.cancellationRequested) {
                        current.cancelAfterStopConfirmed()
                    } else {
                        current.interruptAfterStopConfirmed()
                    }
                    WorkerExecutionInquiry.CONFIRMATION_UNKNOWN -> current.markOutcomeUnknown()
                    WorkerExecutionInquiry.UNTRACKABLE -> current.markUntrackable()
                }
                if (next != current) executions.commitOutcome(current.status, next, result = null)
                next
            }
            StartupExecutionReconciliation(executionId, inquiry, updated?.status) to null
        } catch (_: Exception) {
            // 書き込み失敗時は元の記録を保ち、残りのジョブも照合する。
            StartupExecutionReconciliation(executionId, inquiry, status = null) to
                StartupStorageFinding.ReconciliationWriteFailure("jobs/${jobId.value}/job.json")
        }
    }
}
