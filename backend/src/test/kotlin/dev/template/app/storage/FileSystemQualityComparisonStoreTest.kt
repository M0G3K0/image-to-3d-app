package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.RecordJobInput
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import org.junit.jupiter.api.io.TempDir

class FileSystemQualityComparisonStoreTest {
    @Test
    fun `比較JSONを所有ジョブへ保存して読み戻す`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(UUID.randomUUID())
        RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/mask-1"), null))
        val comparisonId = "comparison-1"
        val bytes = comparisonJson(comparisonId, jobId)

        val relative = store.saveQualityComparison(jobId, comparisonId, bytes)

        assertEquals("quality-comparisons/$comparisonId.json", relative)
        assertContentEquals(bytes, store.findQualityComparison(jobId, comparisonId))
        assertNull(store.findQualityComparison(JobId(UUID.randomUUID()), comparisonId))
    }

    @Test
    fun `比較JSONの所有ジョブまたは比較IDが一致しない場合は拒否する`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(UUID.randomUUID())
        RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/mask-1"), null))

        assertFailsWith<IOException> {
            store.saveQualityComparison(jobId, "comparison-1", comparisonJson("other-id", jobId))
        }
        assertFailsWith<IOException> {
            store.saveQualityComparison(jobId, "comparison-1", comparisonJson("comparison-1", JobId(UUID.randomUUID())))
        }
        assertFailsWith<IllegalArgumentException> {
            store.saveQualityComparison(jobId, "../outside", comparisonJson("../outside", jobId))
        }
    }

    @Test
    fun `原子的な比較記録更新に失敗した場合は前の記録を保つ`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val jobId = JobId(UUID.randomUUID())
        val store = FileSystemJobStore(root, writes)
        RecordJobInput(store, writes) { jobId }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/mask-1"), null))
        val old = comparisonJson("comparison-1", jobId, recordedAt = "2026-12-01T00:00:00Z")
        store.saveQualityComparison(jobId, "comparison-1", old)
        val failing = FileSystemJobStore(
            root,
            writes,
            atomicFileWriter = AtomicFileWriter { _, _ -> throw IOException("simulated disk full") }
        )

        assertFailsWith<IOException> {
            failing.saveQualityComparison(jobId, "comparison-1", comparisonJson("comparison-1", jobId, recordedAt = "2026-12-02T00:00:00Z"))
        }
        assertContentEquals(old, store.findQualityComparison(jobId, "comparison-1"))
        assertEquals(
            listOf("comparison-1.json"),
            Files.list(root.resolve("jobs/${jobId.value}/quality-comparisons")).use { it.map { path -> path.fileName.toString() }.toList() }
        )
    }

    private fun comparisonJson(comparisonId: String, owner: JobId, recordedAt: String = "2026-12-01T00:00:00Z") =
        """{"schemaVersion":1,"comparisonId":"$comparisonId","ownerJobId":"${owner.value}","recordedAt":"$recordedAt","evaluation":{},"observedDeficiency":{},"baseline":{},"trialFrame":{},"trials":[{"changedConditions":[],"executionStatus":"completed","measurements":{}}]}""".toByteArray()
}
