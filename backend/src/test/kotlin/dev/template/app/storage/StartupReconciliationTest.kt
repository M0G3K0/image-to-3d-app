package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.GetJobDisplayState
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionCancellationRequest
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ReconcileSavedStateOnStartup
import dev.template.app.job.ResultId
import dev.template.app.job.StartJobExecution
import dev.template.app.job.StartupStorageFinding
import dev.template.app.job.WorkerExecutionInquiry
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class StartupReconciliationTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `起動時に終端の優先順と停止・継続中・未確認・追跡不能を区別する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val readerResults = mutableMapOf<ExecutionId, WorkerExecutionInquiry>()

        fun start(jobNumber: Int, executionNumber: Int, cancel: Boolean = false): ExecutionId {
            val job = createJob(store, writes, jobNumber)
            val execution = StartJobExecution(store, store, writes) { executionId(executionNumber) }
                .execute(job.id, ProcessingKind("generation"), inputVersionId = null)
            if (cancel) RecordExecutionCancellationRequest(store, writes).execute(execution.id)
            return execution.id
        }

        val interrupted = start(1, 1)
        val cancelled = start(2, 2, cancel = true)
        val stillRunning = start(3, 3)
        val confirmationUnknown = start(4, 4)
        val trackingUnavailable = start(5, 5)
        val inquiryFailed = start(6, 6)
        val failureBeforeInterruption = start(7, 7)
        val failureDespiteCancelRequest = start(8, 8, cancel = true)
        val restoredRunning = start(9, 9)
        RecordExecutionOutcome(store, writes).markOutcomeUnknown(restoredRunning)
        readerResults[interrupted] = WorkerExecutionInquiry.STOPPED
        readerResults[cancelled] = WorkerExecutionInquiry.STOPPED
        readerResults[stillRunning] = WorkerExecutionInquiry.RUNNING
        readerResults[confirmationUnknown] = WorkerExecutionInquiry.CONFIRMATION_UNKNOWN
        readerResults[trackingUnavailable] = WorkerExecutionInquiry.UNTRACKABLE
        readerResults[failureBeforeInterruption] = WorkerExecutionInquiry.PROCESSING_FAILED
        readerResults[failureDespiteCancelRequest] = WorkerExecutionInquiry.PROCESSING_FAILED
        readerResults[restoredRunning] = WorkerExecutionInquiry.RUNNING

        val queried = mutableListOf<ExecutionId>()
        val report = ReconcileSavedStateOnStartup(store, store, { id ->
            queried += id
            readerResults[id] ?: error("照会応答なし")
        }, writes).execute()

        assertEquals(9, report.executions.size)
        assertEquals(ExecutionStatus.INTERRUPTED, store.findExecutionById(interrupted)?.status)
        assertEquals(ExecutionStatus.CANCELLED, store.findExecutionById(cancelled)?.status)
        assertEquals(ExecutionStatus.RUNNING, store.findExecutionById(stillRunning)?.status)
        assertEquals(ExecutionStatus.OUTCOME_UNKNOWN, store.findExecutionById(confirmationUnknown)?.status)
        assertEquals(ExecutionStatus.UNTRACKABLE, store.findExecutionById(trackingUnavailable)?.status)
        assertEquals(ExecutionStatus.OUTCOME_UNKNOWN, store.findExecutionById(inquiryFailed)?.status)
        assertEquals(ExecutionStatus.FAILED, store.findExecutionById(failureBeforeInterruption)?.status)
        assertEquals(ExecutionStatus.FAILED, store.findExecutionById(failureDespiteCancelRequest)?.status)
        assertEquals(ExecutionStatus.RUNNING, store.findExecutionById(restoredRunning)?.status)
        assertEquals(WorkerExecutionInquiry.CONFIRMATION_UNKNOWN, report.executions.single { it.executionId == inquiryFailed }.inquiry)
        assertTrue(report.executions.all { it.status != null })
        assertEquals(9, queried.size)
        assertEquals(
            dev.template.app.job.CurrentExecutionStatus.UNTRACKABLE,
            GetJobDisplayState(store, store, store).execute(jobId(5)).currentExecution?.status
        )
    }

    @Test
    fun `未登録ファイルと読めないジョブは分類して保持し他のジョブの照合を続ける`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val readable = createJob(store, writes, 10)
        val active = StartJobExecution(store, store, writes) { executionId(10) }
            .execute(readable.id, ProcessingKind("generation"), inputVersionId = null)
        val orphan = temp.resolve("jobs/${readable.id.value}/unexpected.tmp").also {
            Files.writeString(it, "preserve me")
        }
        val orphanAtRoot = temp.resolve("jobs/not-a-job.txt").also {
            Files.writeString(it, "also preserve me")
        }
        val unreadableJobId = jobId(11)
        val unreadableDirectory = temp.resolve("jobs/${unreadableJobId.value}")
        Files.createDirectories(unreadableDirectory)
        val corruptMetadata = unreadableDirectory.resolve("job.json").also {
            Files.writeString(it, "{invalid json")
        }
        val originalMetadata = Files.readAllBytes(corruptMetadata)

        val report = ReconcileSavedStateOnStartup(store, store, { WorkerExecutionInquiry.STOPPED }, writes).execute()

        assertEquals(1, report.readableJobCount)
        assertEquals(
            ExecutionStatus.INTERRUPTED,
            store.findExecutionsByJobId(readable.id).single { it.id == active.id }.status
        )
        assertEquals(1, report.executions.size)
        assertTrue(report.findings.contains(StartupStorageFinding.UnregisteredFile("jobs/${readable.id.value}/unexpected.tmp")))
        assertTrue(report.findings.contains(StartupStorageFinding.UnregisteredFile("jobs/not-a-job.txt")))
        assertTrue(report.findings.contains(StartupStorageFinding.UnreadableJob("jobs/${unreadableJobId.value}")))
        assertTrue(Files.exists(orphan))
        assertTrue(Files.exists(orphanAtRoot))
        assertEquals("preserve me", Files.readString(orphan))
        assertEquals("also preserve me", Files.readString(orphanAtRoot))
        assertTrue(Files.exists(corruptMetadata))
        assertTrue(originalMetadata.contentEquals(Files.readAllBytes(corruptMetadata)))
    }

    @Test
    fun `状態照合で以前の成功結果とそのファイルを変更しない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 20)
        val previous = StartJobExecution(store, store, writes) { executionId(20) }
            .execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val output = temp.resolve("previous.mesh").also { Files.writeString(it, "previous result") }
        FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(20)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(previous.id, output)
        val active = StartJobExecution(store, store, writes) { executionId(21) }
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = ResultId(uuid(20)))
        val result = store.findAvailableResultsByJobId(job.id).single()
        val resultPath = store.resolveResultPath(job.id, result.output)
        val resultBytes = Files.readAllBytes(resultPath)

        val queried = mutableListOf<ExecutionId>()
        val report = ReconcileSavedStateOnStartup(store, store, { id ->
            queried += id
            WorkerExecutionInquiry.STOPPED
        }, writes).execute()

        assertEquals(ExecutionStatus.INTERRUPTED, store.findExecutionById(active.id)?.status)
        assertEquals(listOf(active.id), queried)
        assertEquals(listOf(active.id), report.executions.map { it.executionId })
        assertEquals(listOf(result), store.findAvailableResultsByJobId(job.id))
        assertTrue(resultBytes.contentEquals(Files.readAllBytes(resultPath)))
        assertFalse(reportHasRegisteredFilesMarkedUnregistered(store))
        assertEquals(
            dev.template.app.job.LatestExecutionProblemKind.INTERRUPTED,
            GetJobDisplayState(store, store, store).execute(job.id).latestExecutionProblem?.outcome
        )
    }

    private fun reportHasRegisteredFilesMarkedUnregistered(store: FileSystemJobStore): Boolean =
        store.readStartupSnapshot().findings.any { it is StartupStorageFinding.UnregisteredFile }

    private fun createJob(store: FileSystemJobStore, writes: JobWriteCoordinator, number: Int) =
        RecordJobInput(store, writes) { jobId(number) }
            .execute(JobInput(ImageReference("image-$number"), ConfirmedMaskReference("mask-$number"), null))

    private fun jobId(number: Int) = JobId(uuid(number))
    private fun executionId(number: Int) = ExecutionId(uuid(number))
    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
