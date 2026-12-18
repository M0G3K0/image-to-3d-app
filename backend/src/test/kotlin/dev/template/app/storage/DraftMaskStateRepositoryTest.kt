package dev.template.app.storage

import dev.template.app.job.DraftId
import dev.template.app.job.DraftMaskStateRestoreResult
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class DraftMaskStateRepositoryTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `形式不透明な未確定マスク状態を下書き別に保存し再起動後に読み戻す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val draftId = draftId(1)
        createDraft(draftId)
        val original = byteArrayOf(0, 1, 0x80.toByte(), 0xff.toByte())
        val supplied = original.copyOf()

        store.saveDraftMaskState(draftId, supplied)
        supplied[0] = 42

        val restartedStore = FileSystemJobStore(temp, writes)
        val restored = assertIs<DraftMaskStateRestoreResult.Restored>(restartedStore.restoreDraftMaskState(draftId))
        assertContentEquals(original, restored.bytes)
        assertTrue(restored.unsavedEditsMayHaveBeenLost)
        assertTrue(draftMaskPath(draftId).startsWith(temp.resolve("drafts")))

        restored.bytes[0] = 99
        val restoredAgain = assertIs<DraftMaskStateRestoreResult.Restored>(restartedStore.restoreDraftMaskState(draftId))
        assertContentEquals(original, restoredAgain.bytes)

        val otherDraft = draftId(2)
        createDraft(otherDraft)
        assertEquals(DraftMaskStateRestoreResult.NoSavedState, restartedStore.restoreDraftMaskState(otherDraft))
    }

    @Test
    fun `保存なしと空データを区別し空データで保存済み状態を変えない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val id = draftId(3)
        createDraft(id)
        assertEquals(DraftMaskStateRestoreResult.NoSavedState, store.restoreDraftMaskState(id))

        val existing = byteArrayOf(5, 6, 7)
        store.saveDraftMaskState(id, existing)

        assertFailsWith<IllegalArgumentException> { store.saveDraftMaskState(id, byteArrayOf()) }

        val restored = assertIs<DraftMaskStateRestoreResult.Restored>(store.restoreDraftMaskState(id))
        assertContentEquals(existing, restored.bytes)
    }

    @Test
    fun `保存失敗では前回の状態と確定マスクを保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val id = draftId(4)
        createDraft(id)
        val previous = byteArrayOf(10, 11, 12)
        store.saveDraftMaskState(id, previous)
        val normalWriter = NioAtomicFileWriter()
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicFileWriter = AtomicFileWriter { target, contents ->
                if (target.fileName.toString() == "state.bin") throw IOException("simulated draft-mask write failure")
                normalWriter.replace(target, contents)
            }
        )

        assertFailsWith<IOException> { failingStore.saveDraftMaskState(id, byteArrayOf(20, 21)) }

        val restored = assertIs<DraftMaskStateRestoreResult.Restored>(store.restoreDraftMaskState(id))
        assertContentEquals(previous, restored.bytes)
        val storedFiles = Files.list(draftMaskPath(id).parent).use { paths ->
            paths.map { it.fileName.toString() }.toList()
        }
        assertEquals(listOf("state.bin"), storedFiles)
    }

    @Test
    fun `読み戻せない保存状態は自動修復せず確定マスクを保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val id = draftId(5)
        createDraft(id)
        store.saveDraftMaskState(id, byteArrayOf(1, 2, 3))
        val stateFile = draftMaskPath(id)
        Files.delete(stateFile)
        Files.createDirectory(stateFile)

        assertEquals(DraftMaskStateRestoreResult.Unrestorable, store.restoreDraftMaskState(id))

        assertTrue(Files.isDirectory(stateFile))
    }

    @Test
    fun `未確定マスク状態はジョブ外の下書き領域に保存される`() {
        val store = FileSystemJobStore(temp)
        val id = draftId(6)
        createDraft(id)
        store.saveDraftMaskState(id, byteArrayOf(3, 2, 1))
        val directory = temp.resolve("drafts/${id.value}")
        assertTrue(draftMaskPath(id).startsWith(directory))
        assertFalse(draftMaskPath(id).startsWith(temp.resolve("jobs")))
        assertTrue(Files.isRegularFile(draftMaskPath(id)))
    }

    private fun createDraft(id: DraftId) {
        val directory = temp.resolve("drafts/${id.value}")
        Files.createDirectories(directory)
        Files.writeString(directory.resolve("draft.json"), "{}")
    }

    private fun draftMaskPath(id: DraftId) = temp.resolve("drafts/${id.value}/draft-mask/state.bin")

    private fun draftId(number: Int) =
        DraftId(UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}"))
}
