package dev.template.app.worker

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionFailureReason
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
import java.util.UUID
import java.util.concurrent.TimeUnit
import org.junit.jupiter.api.io.TempDir
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class FinalizeSmoothShadingResultTest {
    @Test
    fun `実ワーカーの滑らかさ調整は形を保つ新しい版となり条件を記録する`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(uuid("smooth-job"))
        val job = RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("image-ref"), ConfirmedMaskReference("mask-ref"), null))
        val ids = listOf(ExecutionId(uuid("smooth-source")), ExecutionId(uuid("smooth-result"))).iterator()
        val start = StartJobExecution(store, store, writes) { ids.next() }
        val sourceExecution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val sourceObj = root.resolve("source.obj")
        Files.writeString(sourceObj, sourceMesh())
        val resultFinalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes),
            store,
            FileSystemResultFiles(root),
            writes
        )
        val sourceResult = resultFinalizer.execute(sourceExecution.id, sourceObj, "obj")
        val sourceVersionId = assertNotNull(sourceResult.resultId)
        val sourceVersion = store.findAvailableResultsByJobId(job.id).single()
        val sourceBytes = Files.readAllBytes(store.resolveResultPath(job.id, sourceVersion.output))

        val conditions = mapOf("creaseAngleDegrees" to "90")
        val execution = start.execute(
            job.id,
            ProcessingKind(FinalizeSmoothShadingResult.PROCESSING_KIND),
            sourceVersionId,
            conditions
        )
        val workspace = WorkerExecutionWorkspaces(root).create(
            execution.id,
            mapOf("mesh" to store.resolveResultPath(job.id, sourceVersion.output))
        )
        val finalized = WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            assertIs<WorkerSubmission.Accepted>(
                worker.executions.submit(
                    workspace.request(ProcessingKind(FinalizeSmoothShadingResult.PROCESSING_KIND), conditions)
                )
            )
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            var inquiry: WorkerInquiry = worker.executions.inquire(execution.id)
            while (inquiry is WorkerInquiry.Found && inquiry.execution.state == WorkerExecutionState.RUNNING &&
                System.nanoTime() < deadline
            ) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(execution.id)
            }
            val completed = assertIs<WorkerInquiry.Found>(inquiry).execution
            assertEquals(WorkerExecutionState.SUCCEEDED, completed.state)

            assertFailsWith<IllegalStateException> {
                FinalizeSmoothShadingResult(store, resultFinalizer, RecordExecutionOutcome(store, writes)).execute(
                    completed.copy(appliedConditions = completed.appliedConditions + ("creaseAngleDegrees" to "30")),
                    workspace
                )
            }
            assertEquals(1, store.findAvailableResultsByJobId(job.id).size)
            assertEquals(ExecutionStatus.RUNNING, store.findExecutionById(execution.id)?.status)
            FinalizeSmoothShadingResult(store, resultFinalizer, RecordExecutionOutcome(store, writes)).execute(completed, workspace)
        }

        assertEquals(ExecutionStatus.SUCCEEDED, finalized.status)
        val resultId = assertNotNull(finalized.resultId)
        val versions = store.findAvailableResultsByJobId(job.id)
        assertEquals(2, versions.size)
        val source = versions.single { it.id == sourceVersionId }
        val result = versions.single { it.id == resultId }
        assertEquals(sourceVersionId, result.inputVersionId)
        assertEquals("smooth_shading", result.processingKind.value)
        assertEquals("obj", result.outputFormatIdentifier)
        assertEquals(conditions, result.operationConditions)
        assertEquals("90", result.appliedConditions["creaseAngleDegrees"])
        assertEquals("area-weighted-crease-angle-1", result.appliedConditions["algorithmVersion"])
        assertEquals(resultId, store.findCurrentVersionByJobId(job.id))
        assertContentEquals(sourceBytes, Files.readAllBytes(store.resolveResultPath(job.id, source.output)))

        val output = Files.readString(store.resolveResultPath(job.id, result.output))
        val vertexLines = output.lineSequence().filter { it.startsWith("v ") }.toList()
        val faceLines = output.lineSequence().filter { it.startsWith("f ") }.toList()
        assertEquals(sourceMesh().lineSequence().filter { it.startsWith("v ") }.toList(), vertexLines)
        assertEquals(2, faceLines.size)
        assertTrue(output.lineSequence().any { it.startsWith("vn ") })
        assertTrue(faceLines.all { line -> line.split(Regex("\\s+")).drop(1).all { it.split('/').size == 3 } })
    }

    @Test
    fun `法線を定められない失敗を保存し入力版を保持して結果版を作らない`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(uuid("normal-failure-job"))
        val job = RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("image-ref"), ConfirmedMaskReference("mask-ref"), null))
        val executionIds = listOf(ExecutionId(uuid("normal-failure-source")), ExecutionId(uuid("normal-failure-run"))).iterator()
        val start = StartJobExecution(store, store, writes) { executionIds.next() }
        val sourceExecution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val sourceObj = root.resolve("normal-failure-source.obj")
        val sourceBytes = normalUndeterminedMesh()
        Files.write(sourceObj, sourceBytes)
        val resultFinalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes),
            store,
            FileSystemResultFiles(root),
            writes
        )
        val sourceResult = resultFinalizer.execute(sourceExecution.id, sourceObj, "obj")
        val sourceVersionId = assertNotNull(sourceResult.resultId)
        val sourceVersion = store.findAvailableResultsByJobId(job.id).single()
        val sourceOutputPath = store.resolveResultPath(job.id, sourceVersion.output)
        val resultCountBefore = store.findAvailableResultsByJobId(job.id).size

        val execution = start.execute(
            job.id,
            ProcessingKind(FinalizeSmoothShadingResult.PROCESSING_KIND),
            sourceVersionId,
            mapOf("creaseAngleDegrees" to "180")
        )
        val workspace = WorkerExecutionWorkspaces(root).create(
            execution.id,
            mapOf("mesh" to sourceOutputPath)
        )
        val failedSnapshot = WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            assertIs<WorkerSubmission.Accepted>(
                worker.executions.submit(
                    workspace.request(
                        ProcessingKind(FinalizeSmoothShadingResult.PROCESSING_KIND),
                        mapOf("creaseAngleDegrees" to "180")
                    )
                )
            )
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            var inquiry: WorkerInquiry = worker.executions.inquire(execution.id)
            while (inquiry is WorkerInquiry.Found && inquiry.execution.state == WorkerExecutionState.RUNNING &&
                System.nanoTime() < deadline
            ) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(execution.id)
            }
            val failed = assertIs<WorkerInquiry.Found>(inquiry).execution
            assertEquals(WorkerExecutionState.FAILED, failed.state)
            assertEquals("normal_undetermined", failed.failureReason)
            assertEquals(emptyList(), failed.outputReferences)
            assertTrue(Files.list(workspace.directory.resolve("outputs")).use { it.findAny().isEmpty })
            failed
        }

        val recorded = FinalizeSmoothShadingResult(store, resultFinalizer, RecordExecutionOutcome(store, writes))
            .fail(failedSnapshot)

        assertEquals(ExecutionStatus.FAILED, recorded.status)
        assertEquals(ExecutionFailureReason.NORMAL_UNDETERMINED, recorded.failureReason)
        assertEquals(sourceVersionId, recorded.inputVersionId)
        assertEquals(null, recorded.resultId)
        assertEquals(sourceVersionId, store.findCurrentVersionByJobId(job.id))
        assertEquals(resultCountBefore, store.findAvailableResultsByJobId(job.id).size)
        assertContentEquals(sourceBytes, Files.readAllBytes(sourceOutputPath))
        val restartedStore = FileSystemJobStore(root, writes)
        assertEquals(ExecutionFailureReason.NORMAL_UNDETERMINED, restartedStore.findExecutionById(execution.id)?.failureReason)
    }

    private fun sourceMesh(): String = """
        v 0 0 0 0.1 0.2 0.3
        v 1 0 0 0.4 0.5 0.6
        v 0 1 0
        v 0 0 2
        vt 0.25 0.75
        vn 9 8 7
        f 1/1/1 2/1/1 3/1/1
        f 2/1/1 1/1/1 4/1/1
    """.trimIndent() + "\n"

    private fun normalUndeterminedMesh(): ByteArray = """
        v 0 0 0
        v 1 0 0
        v 0 1 0
        f 1 2 3
        f 1 3 2
    """.trimIndent().toByteArray()

    private fun uuid(value: String) = UUID.nameUUIDFromBytes(value.toByteArray())
}
