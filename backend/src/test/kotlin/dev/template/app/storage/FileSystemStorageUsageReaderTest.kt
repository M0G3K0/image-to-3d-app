package dev.template.app.storage

import dev.template.app.job.JobId
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class FileSystemStorageUsageReaderTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `保存先と全体・ジョブ別・その他の通常ファイル使用量を返す`() {
        val root = temp.resolve("app-data")
        val firstJob = UUID.fromString("00000000-0000-0000-0000-000000000002")
        val secondJob = UUID.fromString("00000000-0000-0000-0000-000000000001")
        write(root.resolve("jobs/$firstJob/job.json"), "abc")
        write(root.resolve("jobs/$firstJob/results/result.mesh"), "1234567")
        write(root.resolve("jobs/$firstJob/generated-inputs/image.png"), "1234")
        write(root.resolve("jobs/$firstJob/logs/worker.log"), "12")
        write(root.resolve("jobs/$secondJob/job.json"), "12345")
        write(root.resolve("jobs/1-1-1-1-1/item.tmp"), "123456789")
        write(root.resolve("shared.json"), "12345678")
        write(root.resolve(".locks/job.lock"), "123456")

        val usage = GetStorageUsage(FileSystemStorageUsageReader(root)).execute()

        assertEquals(root.toAbsolutePath().normalize(), usage.rootDirectory)
        assertEquals(StorageMeasurement(44, isComplete = true), usage.total)
        assertEquals(
            listOf(
                JobStorageUsage(JobId(secondJob), StorageMeasurement(5, isComplete = true)),
                JobStorageUsage(JobId(firstJob), StorageMeasurement(16, isComplete = true))
            ),
            usage.jobs
        )
        assertEquals(StorageMeasurement(23, isComplete = true), usage.other)
        assertTrue(usage.jobListingIsComplete)
    }

    @Test
    fun `保存先がまだない場合は作成せずゼロ使用量を完全な測定として返す`() {
        val root = temp.resolve("not-created")

        val usage = FileSystemStorageUsageReader(root).read()

        assertFalse(Files.exists(root))
        assertEquals(StorageMeasurement(0, isComplete = true), usage.total)
        assertEquals(emptyList(), usage.jobs)
        assertEquals(StorageMeasurement(0, isComplete = true), usage.other)
        assertTrue(usage.jobListingIsComplete)
    }

    @Test
    fun `下書きの画像と編集状態はジョブ外のその他使用量に含める`() {
        val root = temp.resolve("app-data")
        val draftId = UUID.fromString("00000000-0000-0000-0000-000000000004")
        write(root.resolve("drafts/$draftId/draft.json"), "record")
        write(root.resolve("drafts/$draftId/original.bin"), "original")
        write(root.resolve("drafts/$draftId/draft-mask/state.bin"), "mask")

        val usage = FileSystemStorageUsageReader(root).read()

        assertEquals(StorageMeasurement(18, isComplete = true), usage.total)
        assertTrue(usage.jobs.isEmpty())
        assertEquals(StorageMeasurement(18, isComplete = true), usage.other)
        assertTrue(usage.jobListingIsComplete)
    }

    @Test
    fun `シンボリックリンクをたどらず該当する使用量を不確かとして返す`() {
        val root = temp.resolve("app-data")
        val jobId = UUID.fromString("00000000-0000-0000-0000-000000000003")
        val jobDirectory = root.resolve("jobs/$jobId")
        val outsideFile = temp.resolve("outside-secret.bin")
        write(jobDirectory.resolve("job.json"), "record")
        write(outsideFile, "outside file that must not be counted")
        Files.createSymbolicLink(jobDirectory.resolve("external.bin"), outsideFile)

        val usage = FileSystemStorageUsageReader(root).read()

        assertEquals(StorageMeasurement(6, isComplete = false), usage.total)
        assertEquals(
            listOf(JobStorageUsage(JobId(jobId), StorageMeasurement(6, isComplete = false))),
            usage.jobs
        )
        assertEquals(StorageMeasurement(0, isComplete = true), usage.other)
        assertTrue(usage.jobListingIsComplete)
    }

    private fun write(path: Path, contents: String) {
        Files.createDirectories(path.parent)
        Files.writeString(path, contents)
    }
}
