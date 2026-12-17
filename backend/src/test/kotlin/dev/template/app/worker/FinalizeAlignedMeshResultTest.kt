package dev.template.app.worker

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ResultId
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FileSystemResultFiles
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.storage.JobFileWriteCoordinator
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import java.util.concurrent.TimeUnit
import org.junit.jupiter.api.io.TempDir
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNotNull

class FinalizeAlignedMeshResultTest {
    @Test
    fun `実ワーカーの整列結果を入力版から派生した新しいOBJ版として保存する`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(uuid("job"))
        val job = RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("image-ref"), ConfirmedMaskReference("mask-ref"), null))
        val executionIds = listOf(ExecutionId(uuid("generation")), ExecutionId(uuid("alignment"))).iterator()
        val start = StartJobExecution(store, store, writes) { executionIds.next() }
        val sourceExecution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val sourceObj = root.resolve("source.obj")
        Files.writeString(sourceObj, asymmetricObj())
        val finalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes),
            store,
            FileSystemResultFiles(root),
            writes
        )
        val sourceResult = finalizer.execute(sourceExecution.id, sourceObj, "obj")
        val sourceVersionId = assertNotNull(sourceResult.resultId)
        val sourceVersion = store.findAvailableResultsByJobId(job.id).single()
        val originalBytes = Files.readAllBytes(store.resolveResultPath(job.id, sourceVersion.output))

        val alignmentExecution = start.execute(job.id, ProcessingKind("alignment"), sourceVersionId)
        val workspace = WorkerExecutionWorkspaces(root).create(
            alignmentExecution.id,
            mapOf("mesh" to store.resolveResultPath(job.id, sourceVersion.output))
        )
        val alignedExecution = WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            val submission = assertIs<WorkerSubmission.Accepted>(worker.executions.submit(workspace.request(ProcessingKind("alignment"))))
            assertEquals(WorkerExecutionState.RUNNING, submission.execution.state)
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            var inquiry: WorkerInquiry = worker.executions.inquire(alignmentExecution.id)
            while (inquiry is WorkerInquiry.Found && inquiry.execution.state == WorkerExecutionState.RUNNING && System.nanoTime() < deadline) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(alignmentExecution.id)
            }
            val completed = assertIs<WorkerInquiry.Found>(inquiry).execution
            assertEquals(WorkerExecutionState.SUCCEEDED, completed.state)
            FinalizeAlignedMeshResult(store, finalizer).execute(completed, workspace)
        }

        assertEquals(ExecutionStatus.SUCCEEDED, alignedExecution.status)
        val alignedVersionId = assertNotNull(alignedExecution.resultId)
        val results = store.findAvailableResultsByJobId(job.id)
        assertEquals(2, results.size)
        val restoredSource = results.single { it.id == sourceVersionId }
        val aligned = results.single { it.id == alignedVersionId }
        assertEquals(sourceVersionId, aligned.inputVersionId)
        assertEquals("alignment", aligned.processingKind.value)
        assertEquals("obj", aligned.outputFormatIdentifier)
        assertEquals("true", aligned.appliedConditions["rotationApplied"])
        assertNotNull(aligned.appliedConditions["coordinateTransform"])
        assertEquals(alignedVersionId, store.findCurrentVersionByJobId(job.id))
        assertContentEquals(originalBytes, Files.readAllBytes(store.resolveResultPath(job.id, restoredSource.output)))
        assertEquals(sourceVersionId, store.findExecutionById(alignmentExecution.id)?.inputVersionId)
        assertContentEquals(
            originalBytes,
            Files.readAllBytes(store.resolveResultPath(job.id, restoredSource.output))
        )
        assertEquals(
            Files.readAllBytes(workspace.directory.resolve("outputs/aligned.obj")).toList(),
            Files.readAllBytes(store.resolveResultPath(job.id, aligned.output)).toList()
        )
    }

    private fun asymmetricObj(): String = buildString {
        appendLine("# unequal extents force three distinct PCA axes")
        for (x in listOf(8.0, 12.0)) {
            for (y in listOf(17.0, 23.0)) {
                for (z in listOf(29.0, 31.0)) appendLine("v $x $y $z")
            }
        }
        appendLine("f 1 2 3")
    }

    private fun uuid(value: String) = UUID.nameUUIDFromBytes(value.toByteArray())
}
