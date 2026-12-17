package dev.template.app.preprocessing

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.RecordJobInput
import dev.template.app.storage.AtomicDirectoryRegistrar
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.JobFileWriteCoordinator
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import org.junit.jupiter.api.io.TempDir

class PrepareGeneratedInputTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `変換結果を保存契約へ渡し別のストアから入力と条件を追跡できる`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobInput = JobInput(
            image = ImageReference("images/source-oriented"),
            confirmedMask = ConfirmedMaskReference("masks/confirmed-v7"),
            annotation = null
        )
        val job = RecordJobInput(store, writes) { jobId(1) }.execute(jobInput)
        val image = image(jobInput.image)
        val mask = mask(jobInput.confirmedMask)
        val sourceImageBefore = image.rgb.copyOf()
        val maskBefore = mask.values.copyOf()
        val metadataBefore = Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json"))

        val id = PrepareGeneratedInput(store).prepare(job.id, image, mask)

        val restored = assertNotNull(FileSystemJobStore(temp, writes).findGeneratedInput(job.id, id))
        assertContentEquals(
            byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
            restored.png.copyOfRange(0, 8)
        )
        assertEquals(jobInput.image, restored.conditions.sourceImage)
        assertEquals(jobInput.confirmedMask, restored.conditions.confirmedMask)
        assertEquals("mask-image-v1", restored.conditions.transformContractVersion)
        assertEquals(0, restored.conditions.cropRectangle.left)
        assertEquals(0, restored.conditions.cropRectangle.top)
        assertEquals(2, restored.conditions.cropRectangle.right)
        assertEquals(1, restored.conditions.cropRectangle.bottom)
        assertEquals(3, restored.conditions.outputWidth)
        assertEquals(3, restored.conditions.outputHeight)
        assertEquals(0.85, restored.conditions.foregroundRatio)
        assertEquals(0.5, restored.conditions.backgroundRgb.red)
        assertEquals(0.5, restored.conditions.backgroundRgb.green)
        assertEquals(0.5, restored.conditions.backgroundRgb.blue)
        assertEquals(
            "alpha=sourceAlpha*maskCoverage;rgb=sourceRgb*alpha+0.5*(1-alpha);uint8=truncate",
            restored.conditions.alphaCompositingRule
        )
        assertContentEquals(sourceImageBefore, image.rgb)
        assertContentEquals(maskBefore, mask.values)
        assertContentEquals(metadataBefore, Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json")))
    }

    @Test
    fun `空マスクでは変換結果を登録しない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobInput = JobInput(ImageReference("images/source"), ConfirmedMaskReference("masks/empty"), null)
        val job = RecordJobInput(store, writes) { jobId(2) }.execute(jobInput)

        assertFailsWith<EmptyConfirmedMaskException> {
            PrepareGeneratedInput(store).prepare(job.id, image(jobInput.image), mask(jobInput.confirmedMask, empty = true))
        }

        assertFalse(Files.exists(temp.resolve("jobs/${job.id.value}/generated-inputs")))
    }

    @Test
    fun `保存契約の失敗は失敗として返し準備中のPNGを残さない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobInput = JobInput(ImageReference("images/source"), ConfirmedMaskReference("masks/confirmed"), null)
        val job = RecordJobInput(store, writes) { jobId(3) }.execute(jobInput)
        val before = Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json"))
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicDirectoryRegistrar = AtomicDirectoryRegistrar { _, _ -> throw IOException("simulated publish failure") }
        )

        assertFailsWith<IOException> {
            PrepareGeneratedInput(failingStore).prepare(job.id, image(jobInput.image), mask(jobInput.confirmedMask))
        }

        assertEquals(0L, Files.list(temp.resolve("jobs/${job.id.value}/generated-inputs")).use { it.count() })
        assertContentEquals(before, Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json")))
        assertEquals(jobInput, store.findById(job.id)?.input?.let { JobInput(it.image, it.confirmedMask, it.annotation) })
    }

    @Test
    fun `ジョブの参照と違う画像またはマスクを変換前に拒否する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobInput = JobInput(ImageReference("images/source"), ConfirmedMaskReference("masks/confirmed"), null)
        val job = RecordJobInput(store, writes) { jobId(4) }.execute(jobInput)

        assertFailsWith<IllegalArgumentException> {
            PrepareGeneratedInput(store).prepare(
                job.id,
                image(ImageReference("images/other")),
                mask(jobInput.confirmedMask)
            )
        }
        assertFailsWith<IllegalArgumentException> {
            PrepareGeneratedInput(store).prepare(
                job.id,
                image(jobInput.image),
                mask(ConfirmedMaskReference("masks/other"))
            )
        }
        assertFalse(Files.exists(temp.resolve("jobs/${job.id.value}/generated-inputs")))
    }

    private fun image(reference: ImageReference) = OrientedRgbImage(
        reference = reference,
        width = 3,
        height = 2,
        rgb = ByteArray(3 * 2 * 3) { index -> (index + 1).toByte() },
        alpha = null
    )

    private fun mask(reference: ConfirmedMaskReference, empty: Boolean = false) = ConfirmedMaskCoverage(
        reference = reference,
        width = 3,
        height = 2,
        values = if (empty) DoubleArray(6) else DoubleArray(6) { 1.0 }
    )

    private fun jobId(value: Int) = JobId(UUID.fromString("00000000-0000-0000-0000-${value.toString().padStart(12, '0')}"))
}
