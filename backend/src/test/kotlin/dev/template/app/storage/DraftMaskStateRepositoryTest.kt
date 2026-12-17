package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.DraftMaskStateRestoreResult
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.RecordJobInput
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.Comparator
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
    fun `形式不透明な未確定マスク状態をジョブ別に保存し再起動後に読み戻す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 1)
        val metadataBefore = Files.readAllBytes(jobDirectory(job.id).resolve("job.json"))
        val original = byteArrayOf(0, 1, 0x80.toByte(), 0xff.toByte())
        val supplied = original.copyOf()

        store.saveDraftMaskState(job.id, supplied)
        supplied[0] = 42

        val restartedStore = FileSystemJobStore(temp, writes)
        val restored = assertIs<DraftMaskStateRestoreResult.Restored>(restartedStore.restoreDraftMaskState(job.id))
        assertContentEquals(original, restored.bytes)
        assertTrue(restored.unsavedEditsMayHaveBeenLost)
        assertTrue(draftMaskPath(job.id).startsWith(jobDirectory(job.id)))
        assertContentEquals(metadataBefore, Files.readAllBytes(jobDirectory(job.id).resolve("job.json")))
        assertEquals(job, restartedStore.findById(job.id))

        restored.bytes[0] = 99
        val restoredAgain = assertIs<DraftMaskStateRestoreResult.Restored>(restartedStore.restoreDraftMaskState(job.id))
        assertContentEquals(original, restoredAgain.bytes)

        val otherJob = createJob(store, writes, 2)
        assertEquals(DraftMaskStateRestoreResult.NoSavedState, restartedStore.restoreDraftMaskState(otherJob.id))
    }

    @Test
    fun `保存なしと空データを区別し空データで保存済み状態を変えない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 3)
        assertEquals(DraftMaskStateRestoreResult.NoSavedState, store.restoreDraftMaskState(job.id))

        val existing = byteArrayOf(5, 6, 7)
        store.saveDraftMaskState(job.id, existing)

        assertFailsWith<IllegalArgumentException> { store.saveDraftMaskState(job.id, byteArrayOf()) }

        val restored = assertIs<DraftMaskStateRestoreResult.Restored>(store.restoreDraftMaskState(job.id))
        assertContentEquals(existing, restored.bytes)
        assertEquals(job, store.findById(job.id))
    }

    @Test
    fun `保存失敗では前回の状態と確定マスクを保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 4)
        val previous = byteArrayOf(10, 11, 12)
        store.saveDraftMaskState(job.id, previous)
        val metadataBefore = Files.readAllBytes(jobDirectory(job.id).resolve("job.json"))
        val normalWriter = NioAtomicFileWriter()
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicFileWriter = AtomicFileWriter { target, contents ->
                if (target.fileName.toString() == "state.bin") throw IOException("simulated draft-mask write failure")
                normalWriter.replace(target, contents)
            }
        )

        assertFailsWith<IOException> { failingStore.saveDraftMaskState(job.id, byteArrayOf(20, 21)) }

        val restored = assertIs<DraftMaskStateRestoreResult.Restored>(store.restoreDraftMaskState(job.id))
        assertContentEquals(previous, restored.bytes)
        assertContentEquals(metadataBefore, Files.readAllBytes(jobDirectory(job.id).resolve("job.json")))
        assertEquals(job, store.findById(job.id))
        val storedFiles = Files.list(draftMaskPath(job.id).parent).use { paths ->
            paths.map { it.fileName.toString() }.toList()
        }
        assertEquals(listOf("state.bin"), storedFiles)
    }

    @Test
    fun `読み戻せない保存状態は自動修復せず確定マスクを保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 5)
        store.saveDraftMaskState(job.id, byteArrayOf(1, 2, 3))
        val stateFile = draftMaskPath(job.id)
        Files.delete(stateFile)
        Files.createDirectory(stateFile)

        assertEquals(DraftMaskStateRestoreResult.Unrestorable, store.restoreDraftMaskState(job.id))

        assertTrue(Files.isDirectory(stateFile))
        assertEquals(job, store.findById(job.id))
    }

    @Test
    fun `未確定マスク状態はジョブ管理フォルダ配下にありジョブ削除範囲に含まれる`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 6)
        store.saveDraftMaskState(job.id, byteArrayOf(3, 2, 1))
        val directory = jobDirectory(job.id)
        assertTrue(draftMaskPath(job.id).startsWith(directory))

        writes.withJobWriteLock(job.id) {
            Files.walk(directory).use { paths ->
                paths.sorted(Comparator.reverseOrder()).forEach(Files::delete)
            }
        }

        assertFalse(Files.exists(directory))
    }

    private fun createJob(store: FileSystemJobStore, writes: JobFileWriteCoordinator, number: Int) =
        RecordJobInput(store, writes) { jobId(number) }
            .execute(JobInput(ImageReference("image-$number"), ConfirmedMaskReference("confirmed-mask-$number"), null))

    private fun jobDirectory(jobId: JobId) = temp.resolve("jobs/${jobId.value}")

    private fun draftMaskPath(jobId: JobId) = jobDirectory(jobId).resolve("draft-mask/state.bin")

    private fun jobId(number: Int) =
        JobId(UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}"))
}
