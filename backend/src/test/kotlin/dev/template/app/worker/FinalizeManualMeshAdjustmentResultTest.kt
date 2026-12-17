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

class FinalizeManualMeshAdjustmentResultTest {
    @Test
    fun `実ワーカーの回転と鏡像結果をそれぞれ入力版の子として確定する`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(uuid("job"))
        val job = RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("image-ref"), ConfirmedMaskReference("mask-ref"), null))
        val executionIds = listOf(
            ExecutionId(uuid("generation")),
            ExecutionId(uuid("manual-rotation")),
            ExecutionId(uuid("manual-mirror"))
        ).iterator()
        val start = StartJobExecution(store, store, writes) { executionIds.next() }
        val sourceExecution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val sourceObj = root.resolve("source.obj")
        Files.writeString(sourceObj, sourceMesh())
        val finalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes),
            store,
            FileSystemResultFiles(root),
            writes
        )
        val sourceResult = finalizer.execute(sourceExecution.id, sourceObj, "obj")
        val sourceVersionId = assertNotNull(sourceResult.resultId)
        val originalBytes = Files.readAllBytes(
            store.resolveResultPath(job.id, store.findAvailableResultsByJobId(job.id).single().output)
        )

        val operations = listOf(
            mapOf("adjustment" to "rotate", "axis" to "z", "angleDegrees" to "90"),
            mapOf("adjustment" to "mirror_left_right")
        )
        var parentVersionId = sourceVersionId
        val createdVersionIds = mutableListOf<ResultId>()
        WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            for (operationConditions in operations) {
                val inputVersionId = parentVersionId
                val inputVersion = store.findAvailableResultsByJobId(job.id).single { it.id == inputVersionId }
                val execution = start.execute(
                    job.id,
                    ProcessingKind("manual_adjustment"),
                    inputVersionId,
                    operationConditions
                )
                val workspace = WorkerExecutionWorkspaces(root).create(
                    execution.id,
                    mapOf("mesh" to store.resolveResultPath(job.id, inputVersion.output))
                )
                val submission = assertIs<WorkerSubmission.Accepted>(
                    worker.executions.submit(workspace.request(ProcessingKind("manual_adjustment"), operationConditions))
                )
                assertEquals(WorkerExecutionState.RUNNING, submission.execution.state)
                val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
                var inquiry: WorkerInquiry = worker.executions.inquire(execution.id)
                while (inquiry is WorkerInquiry.Found &&
                    inquiry.execution.state == WorkerExecutionState.RUNNING &&
                    System.nanoTime() < deadline
                ) {
                    Thread.sleep(10)
                    inquiry = worker.executions.inquire(execution.id)
                }
                val completed = assertIs<WorkerInquiry.Found>(inquiry).execution
                assertEquals(WorkerExecutionState.SUCCEEDED, completed.state)
                val finalized = FinalizeManualMeshAdjustmentResult(store, finalizer).execute(completed, workspace)

                assertEquals(ExecutionStatus.SUCCEEDED, finalized.status)
                val versionId = assertNotNull(finalized.resultId)
                val version = store.findAvailableResultsByJobId(job.id).single { it.id == versionId }
                assertEquals(inputVersionId, version.inputVersionId)
                assertEquals("manual_adjustment", version.processingKind.value)
                assertEquals("obj", version.outputFormatIdentifier)
                assertEquals(operationConditions, version.operationConditions)
                assertEquals(operationConditions["adjustment"], version.appliedConditions["manualAdjustment"])
                assertNotNull(version.appliedConditions["coordinateTransform"])
                createdVersionIds += versionId
                parentVersionId = versionId
            }
        }

        val versions = store.findAvailableResultsByJobId(job.id)
        val rotation = versions.single { it.id == createdVersionIds[0] }
        val mirror = versions.single { it.id == createdVersionIds[1] }
        assertEquals(sourceVersionId, rotation.inputVersionId)
        assertEquals(rotation.id, mirror.inputVersionId)
        assertEquals(mirror.id, store.findCurrentVersionByJobId(job.id))
        assertEquals(3, versions.size)
        assertContentEquals(
            originalBytes,
            Files.readAllBytes(store.resolveResultPath(job.id, versions.single { it.id == sourceVersionId }.output))
        )
    }

    private fun sourceMesh(): String = """
        v 1 0 0
        v 3 1 0
        v 2 2 1
        vn 1 -2 3
        f 1//1 2//1 3//1
    """.trimIndent() + "\n"

    private fun uuid(value: String) = UUID.nameUUIDFromBytes(value.toByteArray())
}
