package dev.template.app.quality

import dev.template.app.job.ExecutionFailureReason
import dev.template.app.job.ExecutionId
import dev.template.app.job.JobId
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.CurrentVersionPersistenceException
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.worker.WorkerExecutionClient
import dev.template.app.worker.WorkerExecutionOutputs
import dev.template.app.worker.WorkerExecutionState
import dev.template.app.worker.WorkerExecutionWorkspaces
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerSubmission
import java.nio.file.Path
import java.time.Duration
import java.util.concurrent.TimeUnit

/** 既存のジョブ実行・ワーカー・結果確定の契約を通して一回の生成を行う。 */
class WorkerGenerationTrialExecutor(
    private val jobs: FileSystemJobStore,
    private val appDataRoot: Path,
    private val start: StartJobExecution,
    private val outcomes: RecordExecutionOutcome,
    private val finalizeResult: FinalizeExecutionResult,
    private val worker: WorkerExecutionClient,
    private val maximumWait: Duration = Duration.ofMinutes(30),
    private val pollInterval: Duration = Duration.ofMillis(250)
) : GenerationTrialExecutor {
    init {
        require(!maximumWait.isNegative && !maximumWait.isZero) { "生成試行の最大待機時間は正でなければならない" }
        require(!pollInterval.isNegative && !pollInterval.isZero) { "生成試行の照会間隔は正でなければならない" }
    }

    override fun execute(
        jobId: JobId,
        input: dev.template.app.storage.StoredGeneratedInput,
        requestedConditions: Map<String, String>
    ): GenerationTrialOutcome {
        val startedAt = System.nanoTime()
        val execution = start.execute(
            jobId = jobId,
            processingKind = ProcessingKind(GENERATION),
            inputVersionId = null,
            operationConditions = requestedConditions
        )
        val workspace = try {
            WorkerExecutionWorkspaces(appDataRoot).createFromBytes(
                execution.id,
                mapOf(GENERATED_IMAGE_INPUT to input.png)
            )
        } catch (failure: Exception) {
            outcomes.fail(execution.id)
            return GenerationTrialOutcome.Failed(elapsed(startedAt))
        }
        val request = workspace.request(ProcessingKind(GENERATION), requestedConditions)
        val submitted = worker.submit(request)
        val snapshot = when (submitted) {
            is WorkerSubmission.Rejected -> {
                outcomes.fail(execution.id)
                return GenerationTrialOutcome.Failed(elapsed(startedAt))
            }
            is WorkerSubmission.AcceptanceUnknown -> {
                outcomes.markOutcomeUnknown(execution.id)
                return GenerationTrialOutcome.Unconfirmed("ワーカーの受付結果を確認できない", elapsed(startedAt))
            }
            is WorkerSubmission.AlreadyAttempted -> {
                outcomes.markOutcomeUnknown(execution.id)
                return GenerationTrialOutcome.Unconfirmed("同じ実行IDの受付を再試行しない", elapsed(startedAt))
            }
            is WorkerSubmission.Accepted -> submitted.execution
        }
        val completed = await(execution.id, snapshot)
            ?: return GenerationTrialOutcome.Unconfirmed("ワーカーの実行状態を確認できない", elapsed(startedAt))
        if (completed.state == WorkerExecutionState.FAILED) {
            outcomes.fail(execution.id, runCatching { ExecutionFailureReason.fromCode(completed.failureReason) }.getOrNull())
            return GenerationTrialOutcome.Failed(elapsed(startedAt))
        }
        if (completed.state != WorkerExecutionState.SUCCEEDED) {
            outcomes.markOutcomeUnknown(execution.id)
            return GenerationTrialOutcome.Unconfirmed("ワーカーが実行中のまま応答した", elapsed(startedAt))
        }

        val verified = try {
            WorkerExecutionOutputs.verify(completed, workspace)
        } catch (failure: Exception) {
            outcomes.fail(execution.id)
            return GenerationTrialOutcome.Failed(elapsed(startedAt))
        }
        if (verified.files.size != 1) {
            outcomes.fail(execution.id)
            return GenerationTrialOutcome.Failed(elapsed(startedAt))
        }
        val finalized = try {
            finalizeResult.execute(
                execution.id,
                verified.files.single(),
                verified.outputFormatIdentifier,
                verified.appliedConditions
            )
        } catch (completedButCurrentSelectionFailed: CurrentVersionPersistenceException) {
            // 結果自体は確定済み。選択位置の失敗を生成結果の失敗へ読み替えない。
            completedButCurrentSelectionFailed.completedExecution
        } catch (failure: Exception) {
            outcomes.fail(execution.id)
            return GenerationTrialOutcome.Failed(elapsed(startedAt))
        }
        val result = jobs.findAvailableResultsByJobId(jobId).singleOrNull { it.executionId == execution.id }
            ?: return GenerationTrialOutcome.Unconfirmed("確定結果の参照を読み戻せない", elapsed(startedAt))
        val outputPath = jobs.resolveResultPath(jobId, result.output)
        val size = try {
            java.nio.file.Files.size(outputPath)
        } catch (_: Exception) {
            null
        }
        return GenerationTrialOutcome.Completed(
            result = result,
            actualConditions = result.appliedConditions,
            elapsedMs = elapsed(startedAt),
            storageBytes = size
        )
    }

    private fun await(
        executionId: ExecutionId,
        initial: dev.template.app.worker.WorkerExecutionSnapshot
    ): dev.template.app.worker.WorkerExecutionSnapshot? {
        var snapshot = initial
        val deadline = System.nanoTime() + maximumWait.toNanos()
        while (snapshot.state == WorkerExecutionState.RUNNING) {
            if (System.nanoTime() >= deadline) {
                outcomes.markOutcomeUnknown(executionId)
                return null
            }
            try {
                TimeUnit.NANOSECONDS.sleep(minOf(pollInterval.toNanos(), deadline - System.nanoTime()))
            } catch (interrupted: InterruptedException) {
                Thread.currentThread().interrupt()
                outcomes.markOutcomeUnknown(executionId)
                return null
            }
            when (val inquiry = worker.inquire(executionId)) {
                is WorkerInquiry.Found -> snapshot = inquiry.execution
                is WorkerInquiry.NotFound, is WorkerInquiry.Unavailable -> {
                    outcomes.markOutcomeUnknown(executionId)
                    return null
                }
            }
        }
        return snapshot
    }

    private fun elapsed(startedAt: Long) = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startedAt).coerceAtLeast(0)

    companion object {
        const val GENERATION = "generation"
        const val GENERATED_IMAGE_INPUT = "generatedImage"
    }
}
