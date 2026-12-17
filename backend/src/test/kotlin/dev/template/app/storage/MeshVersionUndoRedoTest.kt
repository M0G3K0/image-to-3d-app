package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.MeshVersionMoveResult
import dev.template.app.job.MeshVersionUndoRedo
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ResultId
import dev.template.app.job.SelectCurrentVersion
import dev.template.app.job.StartJobExecution
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class MeshVersionUndoRedoTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `連続したundoを逆順にredoできる`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 1)
        val root = createVersion(store, writes, job.id, 1, null, "generation")
        val child = createVersion(store, writes, job.id, 2, root, "smoothing")
        val grandchild = createVersion(store, writes, job.id, 3, child, "alignment")
        val history = MeshVersionUndoRedo(store, store, writes)

        assertEquals(MeshVersionMoveResult.Moved(child), history.undo(job.id))
        assertEquals(MeshVersionMoveResult.Moved(root), history.undo(job.id))
        assertEquals(MeshVersionMoveResult.Moved(child), history.redo(job.id))
        assertEquals(MeshVersionMoveResult.Moved(grandchild), history.redo(job.id))
        assertEquals(MeshVersionMoveResult.NoRedoCandidate, history.redo(job.id))
        assertEquals(grandchild, store.findCurrentVersionByJobId(job.id))
    }

    @Test
    fun `根の版はundoできず生成そのものをundo対象にしない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 2)
        val root = createVersion(store, writes, job.id, 4, null, "generation")
        val history = MeshVersionUndoRedo(store, store, writes)

        assertEquals(MeshVersionMoveResult.NoUndoCandidate, history.undo(job.id))
        assertEquals(root, store.findCurrentVersionByJobId(job.id))
    }

    @Test
    fun `履歴選択はundo対象にならずredo候補を破棄する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 3)
        val root = createVersion(store, writes, job.id, 5, null, "generation")
        val firstBranch = createVersion(store, writes, job.id, 6, root, "smoothing")
        val secondBranch = createVersion(store, writes, job.id, 7, root, "alignment")
        val history = MeshVersionUndoRedo(store, store, writes)
        val select = SelectCurrentVersion(store, history, writes)

        select.execute(job.id, secondBranch)
        select.execute(job.id, firstBranch)
        // 履歴選択前の表示位置（secondBranch）へは戻らず、選んだ版の親へundoする。
        assertEquals(MeshVersionMoveResult.Moved(root), history.undo(job.id))
        assertEquals(MeshVersionMoveResult.Moved(firstBranch), history.redo(job.id))
        assertEquals(MeshVersionMoveResult.Moved(root), history.undo(job.id))

        select.execute(job.id, secondBranch)

        assertEquals(MeshVersionMoveResult.NoRedoCandidate, history.redo(job.id))
        assertEquals(secondBranch, store.findCurrentVersionByJobId(job.id))
    }

    @Test
    fun `新しい編集実行の開始でredo候補を破棄する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 4)
        val root = createVersion(store, writes, job.id, 8, null, "generation")
        val child = createVersion(store, writes, job.id, 9, root, "smoothing")
        val history = MeshVersionUndoRedo(store, store, writes)
        assertEquals(MeshVersionMoveResult.Moved(root), history.undo(job.id))

        StartJobExecution(store, store, writes, meshVersionUndoRedo = history, nextExecutionId = { executionId(10) })
            .execute(job.id, ProcessingKind("alignment"), inputVersionId = root)

        assertEquals(MeshVersionMoveResult.NoRedoCandidate, history.redo(job.id))
        assertEquals(root, store.findCurrentVersionByJobId(job.id))
        assertTrue(store.findAvailableResultsByJobId(job.id).any { it.id == child })
    }

    @Test
    fun `メッシュ版を入力にしない生成実行の開始ではredo候補を維持する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 7)
        val root = createVersion(store, writes, job.id, 18, null, "generation")
        val child = createVersion(store, writes, job.id, 19, root, "smoothing")
        val history = MeshVersionUndoRedo(store, store, writes)
        assertEquals(MeshVersionMoveResult.Moved(root), history.undo(job.id))

        StartJobExecution(store, store, writes, meshVersionUndoRedo = history, nextExecutionId = { executionId(20) })
            .execute(job.id, ProcessingKind("generation"), inputVersionId = null)

        assertEquals(MeshVersionMoveResult.Moved(child), history.redo(job.id))
    }

    @Test
    fun `現在版の保存失敗ではundo位置とredo候補を維持する`() {
        val writes = JobFileWriteCoordinator(temp)
        var failSelectionWrite = false
        val normalWriter = NioAtomicFileWriter()
        val store = FileSystemJobStore(
            temp,
            writes,
            atomicFileWriter = AtomicFileWriter { target, bytes ->
                if (failSelectionWrite && target.fileName.toString() == "current-version.json") {
                    throw IOException("simulated disk full")
                }
                normalWriter.replace(target, bytes)
            }
        )
        val job = createJob(store, writes, 8)
        val root = createVersion(store, writes, job.id, 21, null, "generation")
        val child = createVersion(store, writes, job.id, 22, root, "smoothing")
        val history = MeshVersionUndoRedo(store, store, writes)
        assertEquals(MeshVersionMoveResult.Moved(root), history.undo(job.id))

        failSelectionWrite = true
        assertFailsWith<IOException> { history.redo(job.id) }
        assertEquals(root, store.findCurrentVersionByJobId(job.id))

        failSelectionWrite = false
        assertEquals(MeshVersionMoveResult.Moved(child), history.redo(job.id))
    }

    @Test
    fun `undo中に開始済みの裏処理が親版を選択してもredo候補を破棄しない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 5)
        val root = createVersion(store, writes, job.id, 11, null, "generation")
        val child = createVersion(store, writes, job.id, 12, root, "smoothing")
        val grandchild = createVersion(store, writes, job.id, 13, child, "alignment")
        val history = MeshVersionUndoRedo(store, store, writes)
        val pending = StartJobExecution(store, store, writes, meshVersionUndoRedo = history, nextExecutionId = { executionId(14) })
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = child)
        assertEquals(MeshVersionMoveResult.Moved(child), history.undo(job.id))

        val output = temp.resolve("background-result.mesh").also { Files.writeString(it, "background") }
        val completed = FinalizeExecutionResult(
            store,
            dev.template.app.job.RecordExecutionOutcome(store, writes) { ResultId(uuid(15)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(pending.id, output)

        assertNotNull(store.findAvailableResultsByJobId(job.id).singleOrNull { it.id == completed.resultId })
        assertEquals(completed.resultId, store.findCurrentVersionByJobId(job.id))
        assertEquals(MeshVersionMoveResult.CurrentVersionDoesNotMatchRedoParent, history.redo(job.id))
        // 失敗条件でも候補を消費しないため、完了だけでは候補を破棄しない。
        assertEquals(MeshVersionMoveResult.CurrentVersionDoesNotMatchRedoParent, history.redo(job.id))
    }

    private fun createJob(store: FileSystemJobStore, writes: JobWriteCoordinator, number: Int) =
        RecordJobInput(store, writes) { jobId(number) }
            .execute(JobInput(ImageReference("image-$number"), ConfirmedMaskReference("mask-v1"), null))

    private fun createVersion(
        store: FileSystemJobStore,
        writes: JobWriteCoordinator,
        jobId: JobId,
        executionNumber: Int,
        inputVersionId: ResultId?,
        processingKind: String
    ): ResultId {
        val execution = StartJobExecution(store, store, writes) { executionId(executionNumber) }
            .execute(jobId, ProcessingKind(processingKind), inputVersionId)
        val output = temp.resolve("result-$executionNumber.mesh").also { Files.writeString(it, "mesh-$executionNumber") }
        val completed = FinalizeExecutionResult(
            store,
            dev.template.app.job.RecordExecutionOutcome(store, writes) { ResultId(uuid(executionNumber)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(execution.id, output)
        return checkNotNull(completed.resultId)
    }

    private fun jobId(number: Int) = JobId(uuid(number))
    private fun executionId(number: Int) = ExecutionId(uuid(number))
    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
