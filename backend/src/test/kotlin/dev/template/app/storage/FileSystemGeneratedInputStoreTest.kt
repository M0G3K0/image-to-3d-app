package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.RecordJobInput
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.util.Base64
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class FileSystemGeneratedInputStoreTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `生成用PNGと版付き変換記録を所有ジョブに登録し読み戻す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(1) }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/confirmed-1"), null))
        val jobMetadataBefore = Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json"))
        val png = samplePng()
        val conditions = sampleConditions()

        val id = store.registerGeneratedInput(job.id, png, conditions)

        val restartedStore = FileSystemJobStore(temp, writes)
        val restored = assertNotNull(restartedStore.findGeneratedInput(job.id, id))
        assertEquals(job.id, restored.jobId)
        assertEquals(id, restored.id)
        assertContentEquals(png, restored.png)
        assertEquals(conditions, restored.conditions)
        assertContentEquals(jobMetadataBefore, Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json")))

        val otherJob = RecordJobInput(store, writes) { jobId(5) }
            .execute(JobInput(ImageReference("images/other-source.png"), ConfirmedMaskReference("masks/other-mask"), null))
        assertNull(restartedStore.findGeneratedInput(otherJob.id, id))

        val entry = temp.resolve("jobs/${job.id.value}/generated-inputs/${id.value}")
        assertTrue(Files.isRegularFile(entry.resolve("image.png")))
        val record = Files.readString(entry.resolve("record.json"))
        assertTrue(record.contains("\"schemaVersion\":1"))
        assertTrue(record.contains("\"jobId\":\"${job.id.value}\""))
        assertTrue(record.contains("\"generatedImageReference\":\"generated-inputs/${id.value}/image.png\""))
        assertTrue(record.contains("\"transformContractVersion\":\"mask-image-v1\""))
    }

    @Test
    fun `変換記録の書き込み失敗では部分登録を残さず既存データを保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(2) }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/confirmed-1"), "keep"))
        val existingId = store.registerGeneratedInput(job.id, samplePng(), sampleConditions())
        val jobMetadataBefore = Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json"))
        val nioWriter = NioAtomicFileWriter()
        var writesCount = 0
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicFileWriter = AtomicFileWriter { target, contents ->
                writesCount += 1
                if (writesCount == 2) throw IOException("simulated record write failure")
                nioWriter.replace(target, contents)
            }
        )

        assertFailsWith<IOException> {
            failingStore.registerGeneratedInput(job.id, samplePng(), sampleConditions())
        }

        val directory = temp.resolve("jobs/${job.id.value}/generated-inputs")
        Files.list(directory).use { entries -> assertEquals(1, entries.count()) }
        assertNotNull(store.findGeneratedInput(job.id, existingId))
        assertContentEquals(jobMetadataBefore, Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json")))
        assertEquals(job.input, store.findById(job.id)?.input)
    }

    @Test
    fun `原子的な登録に失敗した場合は準備中の組を残さない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(3) }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/confirmed-1"), null))
        val jobMetadataBefore = Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json"))
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicDirectoryRegistrar = AtomicDirectoryRegistrar { _, _ ->
                throw IOException("simulated atomic publish failure")
            }
        )

        assertFailsWith<IOException> {
            failingStore.registerGeneratedInput(job.id, samplePng(), sampleConditions())
        }

        val directory = temp.resolve("jobs/${job.id.value}/generated-inputs")
        Files.list(directory).use { entries -> assertEquals(0, entries.count()) }
        assertNull(store.findGeneratedInput(job.id, GeneratedInputId(UUID.fromString("00000000-0000-0000-0000-000000000099"))))
        assertContentEquals(jobMetadataBefore, Files.readAllBytes(temp.resolve("jobs/${job.id.value}/job.json")))
    }

    @Test
    fun `PNG署名がない入力は登録せず保存領域を作らない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(4) }
            .execute(JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/confirmed-1"), null))

        assertFailsWith<IllegalArgumentException> {
            store.registerGeneratedInput(job.id, "not a png".toByteArray(), sampleConditions())
        }

        assertFalse(Files.exists(temp.resolve("jobs/${job.id.value}/generated-inputs")))
    }

    private fun sampleConditions() = GeneratedInputConditions(
        sourceImage = ImageReference("images/source.png"),
        confirmedMask = ConfirmedMaskReference("masks/confirmed-1"),
        cropRectangle = CropRectangle(left = 2, top = 3, right = 8, bottom = 9),
        outputWidth = 9,
        outputHeight = 9,
        transformContractVersion = "mask-image-v1",
        backgroundRgb = NormalizedRgb(0.5, 0.5, 0.5),
        foregroundRatio = 0.85,
        alphaCompositingRule = "source-alpha-times-mask-coverage;source*alpha+background*(1-alpha)"
    )

    private fun samplePng() = Base64.getDecoder().decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/7u0AAAAASUVORK5CYII="
    )

    private fun jobId(value: Int) = JobId(UUID.fromString("00000000-0000-0000-0000-${value.toString().padStart(12, '0')}"))
}
