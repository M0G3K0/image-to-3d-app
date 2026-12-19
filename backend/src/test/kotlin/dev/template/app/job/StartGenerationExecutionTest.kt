package dev.template.app.job

import dev.template.app.storage.CropRectangle
import dev.template.app.storage.GeneratedInputConditions
import dev.template.app.storage.GeneratedInputId
import dev.template.app.storage.NormalizedRgb
import dev.template.app.storage.StoredGeneratedInput
import dev.template.app.worker.WorkerExecutionGateway
import dev.template.app.worker.WorkerExecutionRequest
import dev.template.app.worker.WorkerExecutionSnapshot
import dev.template.app.worker.WorkerExecutionState
import dev.template.app.worker.WorkerExecutionWorkspaces
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerSubmission
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import org.junit.jupiter.api.io.TempDir

class StartGenerationExecutionTest {
    @Test
    fun `受付後は同じ実行IDを再照会しワーカーへ重複送信しない`(@TempDir root: Path) {
        val requestId = executionId(1)
        val repositories = MemoryRepositories(job(1))
        val worker = MemoryWorker(
            onSubmit = { request ->
                assertEquals(requestId, request.executionId)
                WorkerSubmission.Accepted(snapshot(requestId, WorkerExecutionState.RUNNING))
            },
            onInquire = { id -> WorkerInquiry.Found(snapshot(id, WorkerExecutionState.RUNNING)) }
        )
        val service = service(root, repositories, worker)

        val started = service.start(repositories.job.id, requestId)
        val retried = service.start(repositories.job.id, requestId)

        assertEquals(requestId, started.id)
        assertEquals(ExecutionStatus.RUNNING, started.status)
        assertEquals(started.id, retried.id)
        assertEquals(1, worker.submitCount)
        assertEquals(1, worker.inquiryCount)
        assertEquals("generation", started.processingKind.value)
        assertNull(started.inputVersionId)
        assertEquals(repositories.job.input, started.input)
    }

    @Test
    fun `同じジョブの未終端実行があれば別IDの生成を拒否する`(@TempDir root: Path) {
        val repositories = MemoryRepositories(job(2))
        val worker = MemoryWorker(
            onSubmit = { request -> WorkerSubmission.Accepted(snapshot(request.executionId, WorkerExecutionState.RUNNING)) },
            onInquire = { id -> WorkerInquiry.Found(snapshot(id, WorkerExecutionState.RUNNING)) }
        )
        val service = service(root, repositories, worker)
        service.start(repositories.job.id, executionId(2))

        val rejected = assertFailsWith<GenerationStartRejected> {
            service.start(repositories.job.id, executionId(3))
        }

        assertEquals("job_execution_active", rejected.reason)
        assertEquals(1, worker.submitCount)
    }

    @Test
    fun `受付不明とワーカー404は同じIDの照会状態として保ち再送しない`(@TempDir root: Path) {
        val requestId = executionId(4)
        val repositories = MemoryRepositories(job(4))
        val worker = MemoryWorker(
            onSubmit = { WorkerSubmission.AcceptanceUnknown(requestId) },
            onInquire = { WorkerInquiry.NotFound(it) }
        )
        val service = service(root, repositories, worker)

        val started = service.start(repositories.job.id, requestId)
        val queried = service.get(repositories.job.id, requestId)

        assertEquals(ExecutionStatus.OUTCOME_UNKNOWN, started.status)
        assertEquals(ExecutionStatus.OUTCOME_UNKNOWN, queried.status)
        assertEquals(1, worker.submitCount)
        assertEquals(1, worker.inquiryCount)
    }

    @Test
    fun `ワーカーのbusy拒否は理由付き失敗として記録し再実行可能にする`(@TempDir root: Path) {
        val requestId = executionId(5)
        val repositories = MemoryRepositories(job(5))
        val worker = MemoryWorker(
            onSubmit = { WorkerSubmission.Rejected("busy") },
            onInquire = { WorkerInquiry.NotFound(it) }
        )
        val service = service(root, repositories, worker)

        val rejected = assertFailsWith<GenerationStartRejected> {
            service.start(repositories.job.id, requestId)
        }
        val recorded = repositories.findExecutionById(requestId)

        assertEquals("worker_busy", rejected.reason)
        assertEquals(ExecutionStatus.FAILED, recorded?.status)
        assertEquals(ExecutionFailureReason.WORKER_BUSY, recorded?.failureReason)
        assertEquals(1, worker.submitCount)
    }

    private fun service(root: Path, repositories: MemoryRepositories, worker: MemoryWorker) =
        StartGenerationExecution(
            jobs = repositories,
            executions = repositories,
            prepareInput = { id -> storedInput(id) },
            startExecution = StartJobExecution(
                repositories,
                repositories,
                writes = NoOpJobWriteCoordinator,
                nextExecutionId = { error("request ID is supplied by the caller") }
            ),
            outcomes = RecordExecutionOutcome(repositories),
            workspaces = WorkerExecutionWorkspaces(root),
            worker = worker,
            writes = NoOpJobWriteCoordinator,
            finalizeOutput = { _, _ -> error("not used in these tests") }
        )

    private fun storedInput(jobId: JobId) = StoredGeneratedInput(
        id = GeneratedInputId(uuid(101)),
        jobId = jobId,
        png = byteArrayOf(1, 2, 3),
        conditions = GeneratedInputConditions(
            sourceImage = ImageReference("image"),
            confirmedMask = ConfirmedMaskReference("mask"),
            cropRectangle = CropRectangle(0, 0, 0, 0),
            outputWidth = 1,
            outputHeight = 1,
            transformContractVersion = "mask-image-v1",
            backgroundRgb = NormalizedRgb(0.5, 0.5, 0.5),
            foregroundRatio = 0.85,
            alphaCompositingRule = "fixed"
        )
    )

    private fun snapshot(id: ExecutionId, state: WorkerExecutionState) =
        WorkerExecutionSnapshot(id, state)

    private fun job(id: Int): JobRecord = JobRecord(
        JobId(uuid(id)),
        JobInputSnapshot(
            image = ImageReference("jobs/${uuid(id)}/input"),
            confirmedMask = ConfirmedMaskReference("jobs/${uuid(id)}/mask"),
            annotation = "record only"
        )
    )

    private fun executionId(id: Int) = ExecutionId(uuid(id))
    private fun uuid(id: Int) = UUID(0, id.toLong())

    private class MemoryWorker(
        private val onSubmit: (WorkerExecutionRequest) -> WorkerSubmission,
        private val onInquire: (ExecutionId) -> WorkerInquiry
    ) : WorkerExecutionGateway {
        var submitCount = 0
        var inquiryCount = 0

        override fun submit(request: WorkerExecutionRequest): WorkerSubmission {
            submitCount++
            return onSubmit(request)
        }

        override fun inquire(executionId: ExecutionId): WorkerInquiry {
            inquiryCount++
            return onInquire(executionId)
        }
    }

    private class MemoryRepositories(val job: JobRecord) : JobRepository, JobExecutionRepository {
        private val executions = linkedMapOf<ExecutionId, JobExecution>()
        private val results = mutableListOf<AvailableResult>()

        override fun save(job: JobRecord) = Unit
        override fun findById(id: JobId): JobRecord? = job.takeIf { it.id == id }

        override fun saveStarted(execution: JobExecution) {
            check(executions.putIfAbsent(execution.id, execution) == null)
        }

        override fun findExecutionById(id: ExecutionId): JobExecution? = executions[id]

        override fun findExecutionsByJobId(jobId: JobId): List<JobExecution> =
            executions.values.filter { it.jobId == jobId }

        override fun commitOutcome(expectedStatus: ExecutionStatus, execution: JobExecution, result: AvailableResult?) {
            val current = executions[execution.id] ?: error("missing execution")
            check(current.status == expectedStatus)
            executions[execution.id] = execution
            if (result != null) results += result
        }

        override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> =
            results.filter { it.jobId == jobId }
    }
}
