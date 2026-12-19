package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.DeleteJob
import dev.template.app.job.DeleteJobResult
import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.ExecutionId
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.ImageReference
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordJobInput
import dev.template.app.job.StartJobExecution
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.util.UUID
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class JobDeletionStorageTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `削除はジョブ所有データだけを物理削除しレシート外部ファイル他ジョブを残して使用量へ反映する`() {
        val root = temp.resolve("app-data")
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val deletedJobId = jobId(1)
        val otherJobId = jobId(2)
        RecordJobInput(store, writes).execute(input("user-source.png"), deletedJobId)
        RecordJobInput(store, writes).execute(input("other-source.png"), otherJobId)

        val deletedDirectory = root.resolve("jobs/${deletedJobId.value}")
        write(deletedDirectory.resolve("input-assets/asset/original.bin"), "managed input copy")
        write(deletedDirectory.resolve("generated-inputs/image.png"), "generated input")
        write(deletedDirectory.resolve("results/result.obj"), "mesh result")
        write(deletedDirectory.resolve("current-version.json"), "{\"versionId\":\"selected\"}")
        write(deletedDirectory.resolve("quality-comparisons/comparison.json"), "owned comparison")
        write(root.resolve("jobs/${otherJobId.value}/quality-comparisons/other.json"), "other job comparison")

        val draftWrites = DraftFileWriteCoordinator(root)
        val drafts = FileSystemDraftStore(
            root,
            store,
            FileSystemJobInputAssetStore(root, store, writes),
            draftWrites,
            nextDraftId = { DraftId(uuid(99)) }
        )
        val draft = drafts.createFromImage(DraftImageImport(byteArrayOf(7), png(), 1, 1))
        drafts.recordConfirmedJobId(draft.id, deletedJobId)
        drafts.deleteConfirmedDraft(draft.id, deletedJobId)
        val confirmedReceipt = root.resolve("drafts/.confirmed/${draft.id.value}.json")
        val originalInput = temp.resolve("user-source.png").also { Files.writeString(it, "original") }
        val exportedFile = temp.resolve("user-export.obj").also { Files.writeString(it, "exported") }
        val before = FileSystemStorageUsageReader(root).read()
        val ownedBytes = Files.walk(deletedDirectory).use { paths ->
            paths.filter { Files.isRegularFile(it, NOFOLLOW_LINKS) }.mapToLong { Files.size(it) }.sum()
        }

        val result = DeleteJob(store, store, store, writes).execute(deletedJobId)

        assertEquals(DeleteJobResult.DELETED, result)
        assertFalse(Files.exists(deletedDirectory, NOFOLLOW_LINKS))
        assertTrue(Files.isRegularFile(root.resolve("jobs/${otherJobId.value}/job.json")))
        assertTrue(Files.isRegularFile(root.resolve("jobs/${otherJobId.value}/quality-comparisons/other.json")))
        assertTrue(Files.isRegularFile(confirmedReceipt))
        assertEquals(deletedJobId, drafts.findConfirmedJobId(draft.id))
        assertContentEquals("original".toByteArray(), Files.readAllBytes(originalInput))
        assertContentEquals("exported".toByteArray(), Files.readAllBytes(exportedFile))
        assertEquals(null, store.findById(deletedJobId))

        val after = FileSystemStorageUsageReader(root).read()
        assertEquals(before.total.knownBytes - ownedBytes, after.total.knownBytes)
        assertEquals(listOf(otherJobId), after.jobs.map { it.jobId })
        // 実行中の別プロセスと同じロック対象を保つため、.locksの調整ファイルは削除しない。
        assertTrue(Files.isRegularFile(root.resolve(".locks/${deletedJobId.value}.lock")))
    }

    @Test
    fun `処理中と確認不能な状態はジョブ資産を残したまま削除を拒否する`() {
        val root = temp.resolve("active-data")
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val job = RecordJobInput(store, writes).execute(input("image"), jobId(3))
        val execution = StartJobExecution(store, store, writes) { ExecutionId(uuid(3)) }
            .execute(job.id, ProcessingKind("generation"), null)
        val savedJobFile = root.resolve("jobs/${job.id.value}/job.json")
        val before = Files.readAllBytes(savedJobFile)
        val delete = DeleteJob(store, store, store, writes)

        assertEquals(DeleteJobResult.EXECUTION_NOT_CONFIRMED, delete.execute(job.id))
        assertContentEquals(before, Files.readAllBytes(savedJobFile))
        assertEquals(DeleteJobResult.EXECUTION_NOT_CONFIRMED, delete.execute(job.id))
        assertTrue(Files.isRegularFile(savedJobFile))
        assertEquals(ExecutionId(uuid(3)), execution.id)
    }

    private fun input(image: String) = JobInput(ImageReference(image), ConfirmedMaskReference("mask"), null)
    private fun jobId(number: Int) = JobId(uuid(number))
    private fun uuid(number: Int) =
        UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")

    private fun write(path: Path, text: String) {
        Files.createDirectories(path.parent)
        Files.writeString(path, text)
    }

    private fun png(): ByteArray {
        val image = BufferedImage(1, 1, BufferedImage.TYPE_INT_RGB)
        return ByteArrayOutputStream().use { output ->
            check(ImageIO.write(image, "png", output))
            output.toByteArray()
        }
    }
}
