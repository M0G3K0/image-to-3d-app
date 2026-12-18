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
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FileSystemResultFiles
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.storage.JobFileWriteCoordinator
import java.nio.file.Files
import java.nio.file.Path
import java.math.BigInteger
import java.util.UUID
import java.util.concurrent.TimeUnit
import org.junit.jupiter.api.io.TempDir
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs
import kotlin.test.assertNotNull

class FinalizePolygonReductionResultTest {
    @Test
    fun `実ワーカーの削減結果と数を保存し入力版を保全して表示用に返す`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(uuid("job"))
        val job = RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("image-ref"), ConfirmedMaskReference("mask-ref"), null))
        val executionIds = listOf(
            ExecutionId(uuid("generation")),
            ExecutionId(uuid("reduction")),
            ExecutionId(uuid("partial-reduction")),
            ExecutionId(uuid("large-target-reduction"))
        ).iterator()
        val start = StartJobExecution(store, store, writes) { executionIds.next() }
        val sourceExecution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val sourceObj = root.resolve("source.obj")
        Files.writeString(sourceObj, icosahedronObj())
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

        val conditions = mapOf("targetTriangleCount" to "12")
        val reductionExecution = start.execute(
            job.id,
            ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
            sourceVersionId,
            conditions
        )
        val workspace = WorkerExecutionWorkspaces(root).create(
            reductionExecution.id,
            mapOf("mesh" to store.resolveResultPath(job.id, sourceVersion.output))
        )
        val finalized = WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            val submission = assertIs<WorkerSubmission.Accepted>(
                worker.executions.submit(
                    workspace.request(
                        ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
                        conditions
                    )
                )
            )
            assertEquals(WorkerExecutionState.RUNNING, submission.execution.state)
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            var inquiry: WorkerInquiry = worker.executions.inquire(reductionExecution.id)
            while (inquiry is WorkerInquiry.Found &&
                inquiry.execution.state == WorkerExecutionState.RUNNING &&
                System.nanoTime() < deadline
            ) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(reductionExecution.id)
            }
            val completed = assertIs<WorkerInquiry.Found>(inquiry).execution
            assertEquals(WorkerExecutionState.SUCCEEDED, completed.state)
            FinalizePolygonReductionResult(store, finalizer).execute(completed, workspace)
        }

        val reducedVersionId = assertNotNull(finalized.resultId)
        val reducedVersion = store.findAvailableResultsByJobId(job.id).single { it.id == reducedVersionId }
        val partialConditions = mapOf("targetTriangleCount" to "7")
        val partialExecution = start.execute(
            job.id,
            ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
            reducedVersionId,
            partialConditions
        )
        val partialWorkspace = WorkerExecutionWorkspaces(root).create(
            partialExecution.id,
            mapOf("mesh" to store.resolveResultPath(job.id, reducedVersion.output))
        )
        val partial = WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            val submission = assertIs<WorkerSubmission.Accepted>(
                worker.executions.submit(
                    partialWorkspace.request(
                        ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
                        partialConditions
                    )
                )
            )
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            var inquiry: WorkerInquiry = worker.executions.inquire(partialExecution.id)
            while (inquiry is WorkerInquiry.Found &&
                inquiry.execution.state == WorkerExecutionState.RUNNING &&
                System.nanoTime() < deadline
            ) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(partialExecution.id)
            }
            val completed = assertIs<WorkerInquiry.Found>(inquiry).execution
            assertEquals(WorkerExecutionState.SUCCEEDED, completed.state)
            FinalizePolygonReductionResult(store, finalizer).execute(completed, partialWorkspace)
        }

        assertEquals(ExecutionStatus.SUCCEEDED, finalized.status)
        assertEquals(ExecutionStatus.SUCCEEDED, partial.status)
        val partialVersionId = assertNotNull(partial.resultId)
        val versions = store.findAvailableResultsByJobId(job.id)
        assertEquals(3, versions.size)
        val original = versions.single { it.id == sourceVersionId }
        val reduced = versions.single { it.id == reducedVersionId }
        val partialVersion = versions.single { it.id == partialVersionId }
        assertEquals(sourceVersionId, reduced.inputVersionId)
        assertEquals("polygon_reduction", reduced.processingKind.value)
        assertEquals("obj", reduced.outputFormatIdentifier)
        assertEquals(conditions, reduced.operationConditions)
        assertEquals("20", reduced.appliedConditions["triangleCountBefore"])
        assertEquals("12", reduced.appliedConditions["triangleCountAfter"])
        assertEquals("0", reduced.appliedConditions["triangleCountShortfall"])
        assertEquals("target_reached", reduced.appliedConditions["stopReason"])
        assertEquals(reducedVersionId, partialVersion.inputVersionId)
        assertEquals("12", partialVersion.appliedConditions["triangleCountBefore"])
        assertEquals("10", partialVersion.appliedConditions["triangleCountAfter"])
        assertEquals("3", partialVersion.appliedConditions["triangleCountShortfall"])
        assertEquals("candidate_exhausted", partialVersion.appliedConditions["stopReason"])
        assertEquals(partialVersionId, store.findCurrentVersionByJobId(job.id))
        assertContentEquals(originalBytes, Files.readAllBytes(store.resolveResultPath(job.id, original.output)))
        val display = dev.template.app.job.GetJobDisplayState(store, store, store).execute(job.id)
        assertEquals(10, display.currentVersionMeshReduction?.triangleCountAfter)
        assertEquals(12, display.currentVersionMeshReduction?.triangleCountBefore)
        assertEquals(3, display.currentVersionMeshReduction?.triangleCountShortfall)

        val largeTarget = "999999999999999999999999999999999999"
        val largeTargetExecution = start.execute(
            job.id,
            ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
            partialVersionId,
            mapOf("targetTriangleCount" to largeTarget)
        )
        val largeTargetWorkspace = WorkerExecutionWorkspaces(root).create(
            largeTargetExecution.id,
            mapOf("mesh" to store.resolveResultPath(job.id, partialVersion.output))
        )
        val largeTargetFinalized = WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            assertIs<WorkerSubmission.Accepted>(
                worker.executions.submit(
                    largeTargetWorkspace.request(
                        ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
                        mapOf("targetTriangleCount" to largeTarget)
                    )
                )
            )
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            var inquiry: WorkerInquiry = worker.executions.inquire(largeTargetExecution.id)
            while (inquiry is WorkerInquiry.Found &&
                inquiry.execution.state == WorkerExecutionState.RUNNING &&
                System.nanoTime() < deadline
            ) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(largeTargetExecution.id)
            }
            val completed = assertIs<WorkerInquiry.Found>(inquiry).execution
            assertEquals(WorkerExecutionState.SUCCEEDED, completed.state)
            FinalizePolygonReductionResult(store, finalizer).execute(completed, largeTargetWorkspace)
        }
        val largeTargetResultId = assertNotNull(largeTargetFinalized.resultId)
        val largeTargetResult = store.findAvailableResultsByJobId(job.id).single { it.id == largeTargetResultId }
        assertEquals("input_at_or_below_target", largeTargetResult.appliedConditions["stopReason"])
        assertEquals(4, store.findAvailableResultsByJobId(job.id).size)
        val latestDisplay = dev.template.app.job.GetJobDisplayState(store, store, store).execute(job.id)
        assertEquals(BigInteger(largeTarget), latestDisplay.currentVersionMeshReduction?.targetTriangleCount)
        assertEquals(10, latestDisplay.currentVersionMeshReduction?.triangleCountAfter)
    }

    @Test
    fun `保存境界は不一致な削減数を結果版として確定しない`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(uuid("validation-job"))
        val job = RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("image-ref"), ConfirmedMaskReference("mask-ref"), null))
        val ids = listOf(
            ExecutionId(uuid("validation-generation")),
            ExecutionId(uuid("validation-reduction"))
        ).iterator()
        val start = StartJobExecution(store, store, writes) { ids.next() }
        val sourceExecution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val sourceObj = root.resolve("source.obj")
        Files.writeString(sourceObj, icosahedronObj())
        val resultFinalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes),
            store,
            FileSystemResultFiles(root),
            writes
        )
        val source = resultFinalizer.execute(sourceExecution.id, sourceObj, "obj")
        val execution = start.execute(
            job.id,
            ProcessingKind(FinalizePolygonReductionResult.PROCESSING_KIND),
            assertNotNull(source.resultId),
            mapOf("targetTriangleCount" to "12")
        )
        val workspace = WorkerExecutionWorkspaces(root).create(execution.id, mapOf("mesh" to sourceObj))
        val output = workspace.directory.resolve("outputs/reduced.obj")
        Files.writeString(output, icosahedronObj())
        val snapshot = WorkerExecutionSnapshot(
            executionId = execution.id,
            state = WorkerExecutionState.SUCCEEDED,
            outputReferences = listOf("outputs/reduced.obj"),
            outputFormatIdentifier = "obj",
            appliedConditions = mapOf(
                "algorithmVersion" to "test",
                "targetTriangleCount" to "12",
                "triangleCountBefore" to "20",
                "triangleCountAfter" to "11",
                "triangleCountShortfall" to "0",
                "stopReason" to "target_reached",
                "stopConstraints" to "[]"
            )
        )

        assertFailsWith<IllegalStateException> {
            FinalizePolygonReductionResult(store, resultFinalizer).execute(snapshot, workspace)
        }
        assertEquals(1, store.findAvailableResultsByJobId(job.id).size)
        assertEquals(ExecutionStatus.RUNNING, store.findExecutionById(execution.id)?.status)
    }

    private fun icosahedronObj(): String = buildString {
        appendLine("# closed triangular fixture")
        listOf(
            "-1 1.61803398875 0", "1 1.61803398875 0", "-1 -1.61803398875 0", "1 -1.61803398875 0",
            "0 -1 1.61803398875", "0 1 1.61803398875", "0 -1 -1.61803398875", "0 1 -1.61803398875",
            "1.61803398875 0 -1", "1.61803398875 0 1", "-1.61803398875 0 -1", "-1.61803398875 0 1"
        ).forEach { appendLine("v $it") }
        listOf(
            "1 12 6", "1 6 2", "1 2 8", "1 8 11", "1 11 12", "2 6 10", "6 12 5", "12 11 3", "11 8 7", "8 2 9",
            "4 10 5", "4 5 3", "4 3 7", "4 7 9", "4 9 10", "5 10 6", "3 5 12", "7 3 11", "9 7 8", "10 9 2"
        ).forEach { appendLine("f $it") }
    }

    private fun uuid(value: String) = UUID.nameUUIDFromBytes(value.toByteArray())
}
