package dev.template.app.job

import dev.template.app.preprocessing.EmptyConfirmedMaskException
import dev.template.app.storage.StoredGeneratedInput
import dev.template.app.worker.WorkerExecutionGateway
import dev.template.app.worker.WorkerExecutionSnapshot
import dev.template.app.worker.WorkerExecutionState
import dev.template.app.worker.WorkerExecutionWorkspace
import dev.template.app.worker.WorkerExecutionWorkspaces
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerSubmission
import java.io.IOException

/** 画面から生成を開始し、同じ実行IDで現在状態を再照会する境界。 */
interface GenerationExecutionUseCase {
    fun start(jobId: JobId, executionId: ExecutionId): JobExecution
    fun get(jobId: JobId, executionId: ExecutionId): JobExecution
}

/** 利用者に安全に返す生成開始拒否理由。例外文や入力値は含めない。 */
class GenerationStartRejected(val reason: String) : RuntimeException(reason)

/**
 * 確定済み入力を固定した実行として記録し、ワーカーの受付・照会・結果確定へつなぐ。
 * 生成条件とメッシュ形式の意味はワーカー／生成仕様に委ねる。
 */
class StartGenerationExecution(
    private val jobs: JobRepository,
    private val executions: JobExecutionRepository,
    private val prepareInput: (JobId) -> StoredGeneratedInput,
    private val startExecution: StartJobExecution,
    private val outcomes: RecordExecutionOutcome,
    private val workspaces: WorkerExecutionWorkspaces,
    private val worker: WorkerExecutionGateway,
    private val writes: JobWriteCoordinator,
    private val finalizeOutput: (WorkerExecutionSnapshot, WorkerExecutionWorkspace) -> JobExecution
) : GenerationExecutionUseCase {
    override fun start(jobId: JobId, executionId: ExecutionId): JobExecution =
        writes.withJobWriteLock(jobId) {
            val previous = executions.findExecutionById(executionId)
            if (previous != null) {
                if (previous.jobId != jobId || previous.processingKind.value != GENERATION) {
                    throw GenerationStartRejected("execution_id_conflict")
                }
                // 同じIDの再送は保存済み実行の照会だけにし、ワーカー受付を再実行しない。
                return@withJobWriteLock refresh(previous)
            }

            if (jobs.findById(jobId) == null) throw NoSuchElementException("ジョブが見つからない")
            val jobExecutions = executions.findExecutionsByJobId(jobId)
            if (jobExecutions.any { !it.status.isTerminal }) {
                throw GenerationStartRejected("job_execution_active")
            }
            if (executions.findAvailableResultsByJobId(jobId).isNotEmpty()) {
                // 再生成時の新しい版・自動選択の契約が未決のため、初回生成だけを受付ける。
                throw GenerationStartRejected("generation_already_completed")
            }

            val generated = try {
                prepareInput(jobId)
            } catch (_: EmptyConfirmedMaskException) {
                throw GenerationStartRejected("confirmed_mask_empty")
            } catch (_: Exception) {
                throw GenerationStartRejected("job_input_unavailable")
            }
            if (generated.jobId != jobId) throw GenerationStartRejected("job_input_unavailable")

            val workspace = try {
                workspaces.createFromBytes(executionId, mapOf(GENERATED_IMAGE_INPUT to generated.png))
            } catch (_: Exception) {
                throw GenerationStartRejected("generation_workspace_unavailable")
            }
            val conditions = mapOf(
                "generatedInputId" to generated.id.value.toString(),
                "transformContractVersion" to generated.conditions.transformContractVersion
            )
            val execution = try {
                startExecution.execute(
                    jobId = jobId,
                    processingKind = ProcessingKind(GENERATION),
                    inputVersionId = null,
                    operationConditions = conditions,
                    requestedExecutionId = executionId
                )
            } catch (failure: Exception) {
                runCatching { workspaces.discardUnsubmitted(executionId) }
                throw failure
            }
            val request = workspace.request(ProcessingKind(GENERATION), conditions)
            val submitted = try {
                worker.submit(request)
            } catch (interrupted: InterruptedException) {
                Thread.currentThread().interrupt()
                outcomes.markOutcomeUnknown(execution.id)
                return@withJobWriteLock requireExecution(execution.id)
            } catch (_: Exception) {
                outcomes.markOutcomeUnknown(execution.id)
                return@withJobWriteLock requireExecution(execution.id)
            }

            when (submitted) {
                is WorkerSubmission.Accepted ->
                    if (submitted.execution.executionId == execution.id) {
                        applySnapshot(execution, submitted.execution)
                    } else {
                        outcomes.markOutcomeUnknown(execution.id)
                    }
                is WorkerSubmission.AcceptanceUnknown -> outcomes.markOutcomeUnknown(execution.id)
                is WorkerSubmission.AlreadyAttempted -> {
                    outcomes.markOutcomeUnknown(execution.id)
                    refresh(requireExecution(execution.id))
                }
                is WorkerSubmission.Rejected -> {
                    val reason = rejectionReason(submitted.reason)
                    outcomes.fail(execution.id, reason.toRejectedFailureReason())
                    runCatching { workspaces.discardUnsubmitted(executionId) }
                    throw GenerationStartRejected(reason)
                }
            }
        }

    override fun get(jobId: JobId, executionId: ExecutionId): JobExecution =
        writes.withJobWriteLock(jobId) {
            val execution = executions.findExecutionById(executionId)
                ?: throw NoSuchElementException("実行が見つからない")
            if (execution.jobId != jobId || execution.processingKind.value != GENERATION) {
                throw NoSuchElementException("実行が見つからない")
            }
            // 同時ポーリングが同じ成功出力を二重確定しないよう、照会から確定まで直列化する。
            if (execution.status.isTerminal) execution else refresh(execution)
        }

    private fun refresh(execution: JobExecution): JobExecution {
        if (execution.status.isTerminal) return execution
        return when (val inquiry = worker.inquire(execution.id)) {
            is WorkerInquiry.Found -> {
                if (inquiry.execution.executionId != execution.id) {
                    outcomes.markOutcomeUnknown(execution.id)
                } else {
                    applySnapshot(execution, inquiry.execution)
                }
            }
            is WorkerInquiry.NotFound, is WorkerInquiry.Unavailable ->
                // ワーカーの404も応答不能も未受付の証拠にしない。POSTは再送しない。
                outcomes.markOutcomeUnknown(execution.id)
        }
    }

    private fun applySnapshot(
        execution: JobExecution,
        snapshot: WorkerExecutionSnapshot
    ): JobExecution = when (snapshot.state) {
        WorkerExecutionState.RUNNING -> outcomes.confirmRunning(execution.id)
        WorkerExecutionState.FAILED -> outcomes.fail(execution.id, snapshot.failureReason.toFailureReason())
        WorkerExecutionState.SUCCEEDED -> {
            try {
                val workspace = workspaces.openExisting(execution.id)
                    ?: throw IOException("実行作業領域がない")
                finalizeOutput(snapshot, workspace)
            } catch (_: Exception) {
                outcomes.fail(execution.id)
            }
        }
    }

    private fun requireExecution(id: ExecutionId) =
        executions.findExecutionById(id) ?: throw NoSuchElementException("実行記録が見つからない")

    private fun rejectionReason(reason: String): String = when (reason) {
        "busy", "worker_busy" -> "worker_busy"
        "worker_unavailable" -> "worker_unavailable"
        else -> "worker_rejected"
    }

    private fun String?.toFailureReason(): ExecutionFailureReason? =
        runCatching { ExecutionFailureReason.fromCode(this) }.getOrNull()

    private fun String.toRejectedFailureReason(): ExecutionFailureReason = when (this) {
        "worker_busy" -> ExecutionFailureReason.WORKER_BUSY
        "worker_unavailable" -> ExecutionFailureReason.WORKER_UNAVAILABLE
        else -> ExecutionFailureReason.WORKER_REJECTED
    }

    companion object {
        const val GENERATION = "generation"
        const val GENERATED_IMAGE_INPUT = "generatedImage"
    }
}
