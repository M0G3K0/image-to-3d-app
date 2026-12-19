package dev.template.app.job

import dev.template.app.storage.DraftFileWriteCoordinator
import dev.template.app.storage.FileSystemDraftStore
import dev.template.app.storage.FileSystemJobInputAssetStore
import dev.template.app.storage.JobFileWriteCoordinator
import dev.template.app.storage.FileSystemJobStore
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class ConfirmDraftMaskTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `マスク確定で画像とマスクの実体をジョブへ独立登録して下書きを削除する`() {
        val jobs = FileSystemJobStore(temp)
        val drafts = draftStore(jobs)
        val original = byteArrayOf(5, 6, 7)
        val oriented = png(2, 2, BufferedImage.TYPE_INT_RGB)
        val draft = drafts.createFromImage(DraftImageImport(original, oriented, 2, 2))
        drafts.updateAnnotation(draft.id, "右側から見た画像です。\n裏面に注目してください。")
        jobs.saveDraftMaskState(draft.id, png(2, 2, BufferedImage.TYPE_BYTE_GRAY, 1))
        val assets = FileSystemJobInputAssetStore(temp, jobs)
        val useCase = ConfirmDraftMask(
            drafts,
            RecordJobInput(jobs),
            assets,
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(10)) }
        )

        val result = useCase.execute(draft.id, png(2, 2, BufferedImage.TYPE_BYTE_GRAY, 2))
        val stored = assets.findByJobId(result.job.id)!!

        assertEquals(JobId(uuid(10)), result.job.id)
        assertEquals("右側から見た画像です。\n裏面に注目してください。", result.job.input.annotation)
        assertFalse(result.cleanupPending)
        assertTrue(result.created)
        assertTrue(result.job.input.image.value.startsWith("jobs/${result.job.id.value}/input-assets/"))
        assertTrue(result.job.input.confirmedMask.value.startsWith("jobs/${result.job.id.value}/input-assets/"))
        assertContentEquals(original, stored.originalFile)
        assertContentEquals(oriented, stored.orientedImagePng)
        assertContentEquals(png(2, 2, BufferedImage.TYPE_BYTE_GRAY, 2), stored.confirmedMaskPng)
        assertNull(drafts.findById(draft.id))
        assertEquals(result.job.id, drafts.findConfirmedJobId(draft.id))
        assertEquals(
            "右側から見た画像です。\n裏面に注目してください。",
            FileSystemJobStore(temp).findById(result.job.id)?.input?.annotation
        )
        assertFailsWith<NoSuchElementException> { drafts.updateAnnotation(draft.id, "確定後の変更") }
        assertEquals("右側から見た画像です。\n裏面に注目してください。", jobs.findById(result.job.id)?.input?.annotation)
        assertTrue(Files.isRegularFile(temp.resolve("drafts/.confirmed/${draft.id.value}.json")))
        assertTrue(!Files.exists(temp.resolve("drafts/${draft.id.value}/draft-mask/state.bin")))
    }

    @Test
    fun `結果版がない確定直後のジョブから再編集し新しいジョブ入力を作る`() {
        val jobs = FileSystemJobStore(temp)
        val assets = FileSystemJobInputAssetStore(temp, jobs)
        var nextDraftNumber = 20
        val drafts = FileSystemDraftStore(
            temp,
            jobs,
            assets,
            DraftFileWriteCoordinator(temp),
            nextDraftId = { DraftId(uuid(nextDraftNumber++)) }
        )
        val original = byteArrayOf(15, 16, 17)
        val oriented = png(2, 2, BufferedImage.TYPE_INT_RGB)
        val initialMask = png(2, 2, BufferedImage.TYPE_BYTE_GRAY, 2)
        val sourceDraft = drafts.createFromImage(DraftImageImport(original, oriented, 2, 2))
        val sourceJob = ConfirmDraftMask(
            drafts,
            RecordJobInput(jobs),
            assets,
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(30)) }
        ).execute(sourceDraft.id, initialMask).job

        val reeditDraft = CreateReeditDraft(
            drafts,
            JobFileWriteCoordinator(temp)
        ) { requestedJobId ->
            assertEquals(sourceJob.id, requestedJobId)
            // マスク確定直後は成功結果もメッシュ版もまだない。
            JobDisplayState(null, false, null, null)
        }.execute(sourceJob.id)
        val editedMask = png(2, 2, BufferedImage.TYPE_BYTE_GRAY, 9)
        jobs.saveDraftMaskState(reeditDraft.id, editedMask)

        val newJob = ConfirmDraftMask(
            drafts,
            RecordJobInput(jobs),
            assets,
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(31)) }
        ).execute(reeditDraft.id, editedMask).job

        val sourceAfter = jobs.findById(sourceJob.id)!!
        val sourceAssets = assets.findByJobId(sourceJob.id)!!
        val newAssets = assets.findByJobId(newJob.id)!!
        assertTrue(newJob.id != sourceJob.id)
        assertTrue(newJob.input.image != sourceJob.input.image)
        assertTrue(newJob.input.confirmedMask != sourceJob.input.confirmedMask)
        assertContentEquals(initialMask, sourceAssets.confirmedMaskPng)
        assertContentEquals(original, sourceAssets.originalFile)
        assertContentEquals(editedMask, newAssets.confirmedMaskPng)
        assertContentEquals(original, newAssets.originalFile)
        assertEquals(sourceJob.input, sourceAfter.input)
        assertNull(drafts.findById(reeditDraft.id))
    }

    @Test
    fun `空マスクはジョブを作らず下書きと編集状態を残す`() {
        val jobs = FileSystemJobStore(temp)
        val drafts = draftStore(jobs)
        val draft = drafts.createFromImage(DraftImageImport(byteArrayOf(1), png(2, 2, BufferedImage.TYPE_INT_RGB), 2, 2))
        jobs.saveDraftMaskState(draft.id, byteArrayOf(1, 2))
        val useCase = confirm(drafts, jobs)

        assertFailsWith<IllegalArgumentException> { useCase.execute(draft.id, png(2, 2, BufferedImage.TYPE_BYTE_GRAY, 0)) }

        assertNull(jobs.findById(JobId(uuid(10))))
        assertEquals(draft, drafts.findById(draft.id))
        assertEquals(listOf<Byte>(1, 2), (jobs.restoreDraftMaskState(draft.id) as DraftMaskStateRestoreResult.Restored).bytes.toList())
    }

    @Test
    fun `ジョブ入力の保存失敗では新規ジョブを補償削除し下書きを残す`() {
        val jobs = FileSystemJobStore(temp)
        val drafts = draftStore(jobs)
        val draft = drafts.createFromImage(DraftImageImport(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        val failingAssets = object : JobInputAssetRepository {
            override fun storeForJob(jobId: JobId, assets: JobInputAssets): JobRecord = throw IOException("failed")
            override fun findByJobId(jobId: JobId): JobInputAssets? = null
        }
        val useCase = ConfirmDraftMask(
            drafts,
            RecordJobInput(jobs),
            failingAssets,
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(10)) }
        )

        assertFailsWith<IOException> { useCase.execute(draft.id, png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 2)) }

        assertNull(jobs.findById(JobId(uuid(10))))
        assertEquals(draft.copy(pendingJobId = JobId(uuid(10))), drafts.findById(draft.id))
    }

    @Test
    fun `確定ID記録後の削除失敗は成功応答にし再要求で同じジョブを返して削除を完了する`() {
        val jobs = FileSystemJobStore(temp)
        val baseDrafts = draftStore(jobs)
        val draft = baseDrafts.createFromImage(
            DraftImageImport(byteArrayOf(1, 2), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1)
        )
        val flakyDrafts = object : DraftRepository by baseDrafts {
            var failCleanupOnce = true
            override fun deleteConfirmedDraft(draftId: DraftId, jobId: JobId) {
                if (failCleanupOnce) {
                    failCleanupOnce = false
                    throw IOException("cleanup temporarily unavailable")
                }
                baseDrafts.deleteConfirmedDraft(draftId, jobId)
            }
        }
        var idRequests = 0
        val useCase = ConfirmDraftMask(
            flakyDrafts,
            RecordJobInput(jobs),
            FileSystemJobInputAssetStore(temp, jobs),
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { idRequests++; JobId(uuid(10)) }
        )

        val first = useCase.execute(draft.id, png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 2))
        val retry = useCase.execute(draft.id, byteArrayOf())

        assertTrue(first.cleanupPending)
        assertTrue(first.created)
        assertFalse(retry.cleanupPending)
        assertFalse(retry.created)
        assertEquals(first.job.id, retry.job.id)
        assertEquals(1, idRequests)
        assertNull(baseDrafts.findById(draft.id))
        assertEquals(first.job.id, baseDrafts.findConfirmedJobId(draft.id))
    }

    @Test
    fun `入力保存後confirmedJobId記録前の停止を同じ下書き試行IDで回復する`() {
        val jobs = FileSystemJobStore(temp)
        val baseDrafts = draftStore(jobs)
        val draft = baseDrafts.createFromImage(
            DraftImageImport(byteArrayOf(3), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1)
        )
        val assets = FileSystemJobInputAssetStore(temp, jobs)
        val interruptedDrafts = object : DraftRepository by baseDrafts {
            var interruptOnce = true
            override fun recordConfirmedJobId(draftId: DraftId, jobId: JobId) {
                if (interruptOnce) {
                    interruptOnce = false
                    throw IOException("stopped before confirmed id write")
                }
                baseDrafts.recordConfirmedJobId(draftId, jobId)
            }
        }
        val first = ConfirmDraftMask(
            interruptedDrafts,
            RecordJobInput(jobs),
            assets,
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(40)) }
        )

        assertFailsWith<IOException> { first.execute(draft.id, png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 9)) }
        val savedJob = jobs.findById(JobId(uuid(40)))
        assertTrue(savedJob != null)
        assertEquals(null, baseDrafts.findConfirmedJobId(draft.id))
        assertEquals(JobId(uuid(40)), draftStore(jobs).findById(draft.id)?.pendingJobId)

        val retry = ConfirmDraftMask(
            draftStore(jobs),
            RecordJobInput(jobs),
            assets,
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(41)) }
        ).execute(draft.id, png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 8))

        assertEquals(JobId(uuid(40)), retry.job.id)
        assertFalse(retry.created)
        assertFalse(retry.cleanupPending)
        assertEquals(JobId(uuid(40)), draftStore(jobs).findConfirmedJobId(draft.id))
        assertContentEquals(png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 9), assets.findByJobId(retry.job.id)!!.confirmedMaskPng)
    }

    @Test
    fun `confirmedJobId書込み後の再読込不能時はジョブを保持して再要求で回復する`() {
        val jobs = FileSystemJobStore(temp)
        val baseDrafts = draftStore(jobs)
        val draft = baseDrafts.createFromImage(
            DraftImageImport(byteArrayOf(4), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1)
        )
        val uncertainDrafts = object : DraftRepository by baseDrafts {
            var failRead = false
            override fun findConfirmedJobId(draftId: DraftId): JobId? {
                if (failRead) throw IOException("confirmed id read unavailable")
                return baseDrafts.findConfirmedJobId(draftId)
            }
            override fun recordConfirmedJobId(draftId: DraftId, jobId: JobId) {
                baseDrafts.recordConfirmedJobId(draftId, jobId)
                failRead = true
                throw IOException("write result is ambiguous")
            }
        }
        val useCase = ConfirmDraftMask(
            uncertainDrafts,
            RecordJobInput(jobs),
            FileSystemJobInputAssetStore(temp, jobs),
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(42)) }
        )

        assertFailsWith<IOException> { useCase.execute(draft.id, png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 7)) }
        assertTrue(jobs.findById(JobId(uuid(42))) != null)
        assertEquals(JobId(uuid(42)), baseDrafts.findConfirmedJobId(draft.id))

        val retry = ConfirmDraftMask(
            baseDrafts,
            RecordJobInput(jobs),
            FileSystemJobInputAssetStore(temp, jobs),
            jobs,
            jobs,
            DraftFileWriteCoordinator(temp),
            nextConfirmationJobId = { JobId(uuid(43)) }
        ).execute(draft.id, byteArrayOf(1))

        assertEquals(JobId(uuid(42)), retry.job.id)
        assertFalse(retry.created)
        assertEquals(JobId(uuid(42)), baseDrafts.findConfirmedJobId(draft.id))
    }

    private fun confirm(drafts: DraftRepository, jobs: FileSystemJobStore): ConfirmDraftMask = ConfirmDraftMask(
        drafts,
        RecordJobInput(jobs),
        FileSystemJobInputAssetStore(temp, jobs),
        jobs,
        jobs,
        DraftFileWriteCoordinator(temp),
        nextConfirmationJobId = { JobId(uuid(10)) }
    )

    private fun draftStore(jobs: FileSystemJobStore) = FileSystemDraftStore(
        temp, jobs, FileSystemJobInputAssetStore(temp, jobs), DraftFileWriteCoordinator(temp),
        nextDraftId = { DraftId(uuid(20)) }
    )

    private fun png(width: Int, height: Int, type: Int, value: Int = 0): ByteArray {
        val image = BufferedImage(width, height, type)
        if (type == BufferedImage.TYPE_BYTE_GRAY) {
            for (y in 0 until height) for (x in 0 until width) image.raster.setSample(x, y, 0, value)
        }
        return ByteArrayOutputStream().use { output ->
            assertTrue(ImageIO.write(image, "png", output))
            output.toByteArray()
        }
    }

    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
