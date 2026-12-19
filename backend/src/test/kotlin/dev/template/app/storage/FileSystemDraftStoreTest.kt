package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.DraftMaskStateRestoreResult
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobInputAssets
import dev.template.app.job.RecordJobInput
import java.io.IOException
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.nio.file.Files
import java.nio.file.Path
import java.util.Comparator
import java.util.UUID
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class FileSystemDraftStoreTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `画像取込から下書きを保存し再起動後に向き補正後PNGを下書きIDで取得する`() {
        val store = draftStore()
        val original = byteArrayOf(9, 8, 7, 6)
        val oriented = png(2, 3, BufferedImage.TYPE_INT_ARGB)
        val import = DraftImageImport(original, oriented, 2, 3)

        val draft = store.createFromImage(import)
        original[0] = 0
        oriented[0] = 0

        val restarted = draftStore()
        assertEquals(DraftId(uuid(1)), draft.id)
        assertEquals(null, draft.confirmedMask)
        assertEquals(2, draft.width)
        assertEquals(3, draft.height)
        assertContentEquals(byteArrayOf(9, 8, 7, 6), Files.readAllBytes(temp.resolve("drafts/${draft.id.value}/original.bin")))
        assertContentEquals(png(2, 3, BufferedImage.TYPE_INT_ARGB), restarted.readInputImage(draft.id)!!.png)
        assertNull(restarted.readConfirmedMask(draft.id))
        assertEquals(draft, restarted.findById(draft.id))
        assertEquals(draft.id, restarted.currentDraftId())
        assertTrue(temp.resolve("drafts/${draft.id.value}").toFile().isDirectory)
        assertTrue(!temp.resolve("drafts/${draft.id.value}").startsWith(temp.resolve("jobs")))
    }

    @Test
    fun `画像説明を下書きへ保存して再起動後に読み戻し空白だけは説明なしにする`() {
        val store = draftStore()
        val draft = store.createFromImage(DraftImageImport(byteArrayOf(3), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        val note = "右向きの画像です。\n裏側を確認してください。"

        store.updateAnnotation(draft.id, note)

        assertEquals(note, draftStore().findById(draft.id)?.annotation)
        assertNull(draftStore().updateAnnotation(draft.id, " \t\n") .annotation)
        assertNull(draftStore().findById(draft.id)?.annotation)
    }

    @Test
    fun `画像説明は500コードポイントまでを受け付け超過時は保存値を変えない`() {
        val store = draftStore()
        val draft = store.createFromImage(DraftImageImport(byteArrayOf(3), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        val max = "😀".repeat(500)
        store.updateAnnotation(draft.id, max)

        assertEquals(max, draftStore().findById(draft.id)?.annotation)
        assertFailsWith<IllegalArgumentException> { store.updateAnnotation(draft.id, "😀".repeat(501)) }
        assertEquals(max, draftStore().findById(draft.id)?.annotation)
    }

    @Test
    fun `現在の下書きは再起動後に復元し古い下書きの削除では新しい選択を消さない`() {
        var nextId = 0
        val store = draftStore(nextDraftId = { DraftId(uuid(++nextId)) })
        val first = store.createFromImage(DraftImageImport(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        val latest = store.createFromImage(DraftImageImport(byteArrayOf(2), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))

        store.delete(first.id)

        val restarted = draftStore()
        assertEquals(latest.id, restarted.currentDraftId())
        restarted.delete(latest.id)
        assertNull(draftStore().currentDraftId())
    }

    @Test
    fun `現在の下書き記録の更新失敗では既存選択を保ち新しい下書きを公開しない`() {
        val store = draftStore()
        val existing = store.createFromImage(
            DraftImageImport(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1)
        )
        val atomicWriter = NioAtomicFileWriter()
        val failing = FileSystemDraftStore(
            root = temp,
            jobs = FileSystemJobStore(temp),
            jobInputAssets = FileSystemJobInputAssetStore(temp, FileSystemJobStore(temp)),
            writes = DraftFileWriteCoordinator(temp),
            atomicFileWriter = AtomicFileWriter { target, contents ->
                if (target.fileName.toString() == ".current.json") throw IOException("selection write failed")
                atomicWriter.replace(target, contents)
            },
            nextDraftId = { DraftId(uuid(2)) }
        )

        assertFailsWith<IOException> {
            failing.createFromImage(DraftImageImport(byteArrayOf(2), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        }

        assertEquals(existing.id, draftStore().currentDraftId())
        assertNull(draftStore().findById(DraftId(uuid(2))))
    }

    @Test
    fun `確定登録用に元画像と向き補正後画像を読み取り下書き削除で編集状態も除く`() {
        val jobs = FileSystemJobStore(temp)
        val store = draftStore(jobs)
        val original = byteArrayOf(4, 5, 6)
        val oriented = png(2, 1, BufferedImage.TYPE_INT_RGB)
        val draft = store.createFromImage(DraftImageImport(original, oriented, 2, 1))
        jobs.saveDraftMaskState(draft.id, grayscalePng(2, 1))

        val assets = assertNotNull(store.readInputAssets(draft.id))
        assertContentEquals(original, assets.originalFile)
        assertContentEquals(oriented, assets.orientedImagePng)
        assertEquals(2, assets.width)
        assertEquals(1, assets.height)

        store.delete(draft.id)

        assertNull(store.findById(draft.id))
        assertTrue(!Files.exists(temp.resolve("drafts/${draft.id.value}/draft-mask/state.bin")))
        assertFailsWith<NoSuchElementException> { store.delete(draft.id) }
    }

    @Test
    fun `確定済みジョブIDを下書き記録へ永続化して再起動後に読み戻す`() {
        val store = draftStore()
        val draft = store.createFromImage(DraftImageImport(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        val jobId = JobId(uuid(31))

        store.recordConfirmedJobId(draft.id, jobId)

        val restarted = draftStore()
        assertEquals(jobId, restarted.findConfirmedJobId(draft.id))
        assertTrue(Files.readString(temp.resolve("drafts/${draft.id.value}/draft.json")).contains(jobId.value.toString()))
    }

    @Test
    fun `下書きの部分削除後も確定レシートから再試行して残りを削除する`() {
        val jobs = FileSystemJobStore(temp)
        val draft = draftStore(jobs).createFromImage(
            DraftImageImport(byteArrayOf(2), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1)
        )
        val jobId = JobId(uuid(32))
        draftStore(jobs).recordConfirmedJobId(draft.id, jobId)
        var failOnce = true
        val failingStore = FileSystemDraftStore(
            root = temp,
            jobs = jobs,
            jobInputAssets = FileSystemJobInputAssetStore(temp, jobs),
            writes = DraftFileWriteCoordinator(temp),
            nextDraftId = { DraftId(uuid(33)) },
            deleteConfirmedDraftDirectory = { directory ->
                if (failOnce) {
                    failOnce = false
                    Files.delete(directory.resolve("draft.json"))
                    throw IOException("partial cleanup")
                }
                Files.walk(directory).use { paths -> paths.sorted(Comparator.reverseOrder()).forEach(Files::delete) }
            }
        )

        assertFailsWith<IOException> { failingStore.deleteConfirmedDraft(draft.id, jobId) }
        assertEquals(jobId, failingStore.findConfirmedJobId(draft.id))

        val restarted = draftStore(jobs)
        restarted.deleteConfirmedDraft(draft.id, jobId)

        assertEquals(jobId, restarted.findConfirmedJobId(draft.id))
        assertTrue(!Files.exists(temp.resolve("drafts/${draft.id.value}")))
        assertTrue(Files.isRegularFile(temp.resolve("drafts/.confirmed/${draft.id.value}.json")))
    }

    @Test
    fun `確定済みジョブから画像とマスクの実体を独立コピーする`() {
        val jobs = FileSystemJobStore(temp)
        val job = RecordJobInput(jobs) { JobId(uuid(10)) }
            .execute(JobInput(ImageReference("import-pending"), ConfirmedMaskReference("mask-pending"), "memo"))
        val original = byteArrayOf(11, 12, 13)
        val oriented = png(2, 2, BufferedImage.TYPE_INT_RGB)
        val mask = grayscalePng(2, 2)
        val assets = FileSystemJobInputAssetStore(temp, jobs).storeForJob(
            job.id,
            JobInputAssets(original, oriented, mask, width = 2, height = 2)
        )
        assertEquals(job.id, assets.id)
        assertTrue(assets.input.image.value.startsWith("jobs/${job.id.value}/input-assets/"))
        assertTrue(assets.input.confirmedMask.value.startsWith("jobs/${job.id.value}/input-assets/"))

        val draft = draftStore(jobs).createFromJob(job.id)
        val sourceDirectory = temp.resolve("jobs/${job.id.value}")
        Files.walk(sourceDirectory).use { paths ->
            paths.sorted(Comparator.reverseOrder()).forEach(Files::delete)
        }

        val copied = draftStore(jobs)
        assertContentEquals(original, Files.readAllBytes(temp.resolve("drafts/${draft.id.value}/original.bin")))
        assertContentEquals(oriented, copied.readInputImage(draft.id)!!.png)
        assertContentEquals(mask, copied.readConfirmedMask(draft.id))
        assertEquals("memo", draft.annotation)
        assertEquals(draft, copied.findById(draft.id))
        assertEquals(DraftMaskStateRestoreResult.NoSavedState, jobs.restoreDraftMaskState(draft.id))
    }

    @Test
    fun `下書き未確定マスクをDraftIdで保存しジョブ外に置く`() {
        val jobs = FileSystemJobStore(temp)
        val drafts = draftStore(jobs)
        val draft = drafts.createFromImage(DraftImageImport(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        val draftWrites: DraftWriteCoordinator = DraftFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, JobFileWriteCoordinator(temp), draftWrites = draftWrites)

        store.saveDraftMaskState(draft.id, byteArrayOf(0, 1, 2))

        val statePath = temp.resolve("drafts/${draft.id.value}/draft-mask/state.bin")
        assertTrue(Files.isRegularFile(statePath))
        assertTrue(!statePath.startsWith(temp.resolve("jobs")))
        assertEquals(
            DraftMaskStateRestoreResult.Restored(byteArrayOf(0, 1, 2)).bytes.toList(),
            store.restoreDraftMaskState(draft.id).let { (it as DraftMaskStateRestoreResult.Restored).bytes.toList() }
        )
        assertFailsWith<NoSuchElementException> { store.restoreDraftMaskState(DraftId(uuid(99))) }
    }

    @Test
    fun `下書き画像が不正なら中途半端な保存先を公開しない`() {
        val store = draftStore()

        assertFailsWith<IllegalArgumentException> {
            store.createFromImage(DraftImageImport(byteArrayOf(1), byteArrayOf(0, 1), 1, 1))
        }

        assertNull(store.findById(DraftId(uuid(1))))
        assertTrue(!Files.exists(temp.resolve("drafts")))
    }

    @Test
    fun `下書き書き込み失敗では登録済みの下書きを公開しない`() {
        val jobs = FileSystemJobStore(temp)
        val failing = FileSystemDraftStore(
            root = temp,
            jobs = jobs,
            jobInputAssets = FileSystemJobInputAssetStore(temp, jobs),
            writes = DraftFileWriteCoordinator(temp),
            atomicFileWriter = AtomicFileWriter { _, _ -> throw IOException("test write failure") },
            nextDraftId = { DraftId(uuid(1)) }
        )

        assertFailsWith<IOException> {
            failing.createFromImage(DraftImageImport(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), 1, 1))
        }

        assertNull(failing.findById(DraftId(uuid(1))))
        val draftsDirectory = temp.resolve("drafts")
        assertTrue(Files.isDirectory(draftsDirectory))
        Files.list(draftsDirectory).use { entries -> assertTrue(entries.findAny().isEmpty) }
    }

    @Test
    fun `ジョブ入力実体の書き込み失敗ではジョブ参照を変更しない`() {
        val jobs = FileSystemJobStore(temp)
        val job = RecordJobInput(jobs) { JobId(uuid(12)) }
            .execute(JobInput(ImageReference("image-original"), ConfirmedMaskReference("mask-original"), null))
        val failing = FileSystemJobInputAssetStore(
            root = temp,
            jobs = jobs,
            atomicFileWriter = AtomicFileWriter { _, _ -> throw IOException("test write failure") }
        )

        assertFailsWith<IOException> {
            failing.storeForJob(job.id, JobInputAssets(byteArrayOf(1), png(1, 1, BufferedImage.TYPE_INT_RGB), grayscalePng(1, 1), 1, 1))
        }

        assertEquals(job, jobs.findById(job.id))
        val assetDirectory = temp.resolve("jobs/${job.id.value}/input-assets")
        Files.list(assetDirectory).use { entries -> assertTrue(entries.findAny().isEmpty) }
    }

    private fun draftStore(
        jobs: FileSystemJobStore = FileSystemJobStore(temp),
        nextDraftId: () -> DraftId = { DraftId(uuid(1)) }
    ) = FileSystemDraftStore(
        root = temp,
        jobs = jobs,
        jobInputAssets = FileSystemJobInputAssetStore(temp, jobs),
        writes = DraftFileWriteCoordinator(temp),
        nextDraftId = nextDraftId
    )

    private fun png(width: Int, height: Int, imageType: Int): ByteArray {
        val image = BufferedImage(width, height, imageType)
        for (y in 0 until height) for (x in 0 until width) image.setRGB(x, y, (x * 0x330000) or (y * 0x003300) or 0x000033)
        return ByteArrayOutputStream().use { output ->
            check(ImageIO.write(image, "png", output))
            output.toByteArray()
        }
    }

    private fun grayscalePng(width: Int, height: Int): ByteArray {
        val image = BufferedImage(width, height, BufferedImage.TYPE_BYTE_GRAY)
        image.raster.setSample(0, 0, 0, 255)
        return ByteArrayOutputStream().use { output ->
            check(ImageIO.write(image, "png", output))
            output.toByteArray()
        }
    }

    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
