package dev.template.app.desktop

import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.DraftInputImage
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftRecord
import dev.template.app.job.DraftInputAssets
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.InputImageAnnotation
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import org.springframework.http.HttpHeaders
import org.springframework.http.MediaType
import org.springframework.mock.web.MockMultipartFile
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.content
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.nio.file.Path
import java.util.UUID
import javax.imageio.ImageIO
import kotlin.test.assertEquals
import kotlin.test.assertNotNull

class DraftImageControllerTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `対応形式の画像から下書きを作り向き補正済み画像を取得できる`() {
        val drafts = MemoryDraftRepository()
        val lifecycle = lifecycle()
        val mvc = MockMvcBuilders.standaloneSetup(DraftImageController(drafts, lifecycle)).build()
        val original = byteArrayOf(0xff.toByte(), 0xd8.toByte(), 0xff.toByte(), 1)
        val oriented = png(2, 1)

        val response = mvc.perform(
            multipart("/api/drafts")
                .file(MockMultipartFile("originalFile", "photo.jpg", "image/jpeg", original))
                .file(MockMultipartFile("orientedImagePng", "oriented.png", "image/png", oriented))
                .param("width", "2")
                .param("height", "1")
                .header(HttpHeaders.ORIGIN, lifecycle.status()!!.backendAddress)
        ).andExpect(status().isCreated)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"width\":2")))
            .andReturn().response.contentAsString

        val draft = drafts.created
        assertNotNull(draft)
        assertEquals(original.toList(), draft.originalFile.toList())
        assertEquals(oriented.toList(), draft.orientedImagePng.toList())
        val id = drafts.record!!.id.value
        mvc.perform(get("/api/drafts/$id/input-image"))
            .andExpect(status().isOk)
            .andExpect(content().contentType(MediaType.IMAGE_PNG))
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(header().string("X-Image-Width", "2"))
            .andExpect(header().string("X-Image-Height", "1"))
            .andExpect(content().bytes(oriented))
        assert(response.contains(id.toString()))
    }

    @Test
    fun `下書き作成は別オリジンと未対応形式を拒否する`() {
        val drafts = MemoryDraftRepository()
        val lifecycle = lifecycle()
        val mvc = MockMvcBuilders.standaloneSetup(DraftImageController(drafts, lifecycle)).build()
        mvc.perform(request("http://other.example"))
            .andExpect(status().isForbidden)
        mvc.perform(request(lifecycle.status()!!.backendAddress))
            .andExpect(status().isBadRequest)
        assertEquals(null, drafts.record)
    }

    @Test
    fun `元画像の容量と展開画素数の上限を別々に検証する`() {
        kotlin.test.assertFailsWith<IllegalArgumentException> {
            DraftImageImportPolicy.validate(byteArrayOf(1), png(1, 1), 4_001, 4_000)
        }
        kotlin.test.assertFailsWith<IllegalArgumentException> {
            DraftImageImportPolicy.validate(ByteArray(DraftImageImportPolicy.MAX_ORIGINAL_BYTES + 1), png(1, 1), 1, 1)
        }
        kotlin.test.assertFailsWith<IllegalArgumentException> {
            DraftImageImportPolicy.validate(byteArrayOf(1), ByteArray(DraftImageImportPolicy.MAX_ORIENTED_PNG_BYTES + 1), 1, 1)
        }
        DraftImageImportPolicy.validate(
            byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a),
            png(4_000, 4_000),
            4_000,
            4_000
        )
    }

    @Test
    fun `向き補正済みPNGの実寸と申告寸法が一致しない場合は拒否する`() {
        kotlin.test.assertFailsWith<IllegalArgumentException> {
            DraftImageImportPolicy.validate(
                byteArrayOf(0xff.toByte(), 0xd8.toByte(), 0xff.toByte()),
                png(2, 1),
                1,
                2
            )
        }
    }

    @Test
    fun `存在しない下書きの画像取得は404を返す`() {
        val mvc = MockMvcBuilders.standaloneSetup(DraftImageController(MemoryDraftRepository(), lifecycle())).build()
        mvc.perform(get("/api/drafts/${UUID.randomUUID()}/input-image"))
            .andExpect(status().isNotFound)
    }

    @Test
    fun `最後に開いた下書きを照会できる`() {
        val drafts = MemoryDraftRepository()
        val mvc = MockMvcBuilders.standaloneSetup(DraftImageController(drafts, lifecycle())).build()
        mvc.perform(get("/api/drafts/current"))
            .andExpect(status().isNoContent)
        val id = DraftId(UUID.randomUUID())
        drafts.current = id
        mvc.perform(get("/api/drafts/current"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(content().string(org.hamcrest.Matchers.containsString(id.value.toString())))
    }

    private fun lifecycle(): DesktopAppLifecycle {
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter { object : OwnedWorker {
            override val port = 43218
            override fun stop() = dev.template.app.worker.WorkerStopResult.STOPPED
            override fun release() = Unit
            override fun submitExecution(request: dev.template.app.worker.WorkerExecutionRequest) = error("not used")
            override fun inquireExecution(executionId: dev.template.app.job.ExecutionId) = error("not used")
        } })
        lifecycle.start(43217)
        return lifecycle
    }

    private fun request(origin: String) = multipart("/api/drafts")
        .file(MockMultipartFile("originalFile", "file.gif", "image/gif", "GIF89a".toByteArray()))
        .file(MockMultipartFile("orientedImagePng", "oriented.png", "image/png", png(1, 1)))
        .param("width", "1")
        .param("height", "1")
        .header(HttpHeaders.ORIGIN, origin)

    private fun png(width: Int, height: Int): ByteArray {
        val image = BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB)
        val output = ByteArrayOutputStream()
        check(ImageIO.write(image, "png", output))
        return output.toByteArray()
    }

    private class MemoryDraftRepository : DraftRepository {
        var record: DraftRecord? = null
        var created: DraftImageImport? = null
        var current: DraftId? = null
        override fun createFromImage(image: DraftImageImport): DraftRecord {
            created = image
            return DraftRecord(
                DraftId(UUID.randomUUID()),
                ImageReference("drafts/input/original.bin"),
                null,
                image.width,
                image.height
            ).also { record = it }
        }
        override fun createFromJob(jobId: JobId): DraftRecord = error("not used")
        override fun readInputImage(draftId: DraftId) = record?.takeIf { it.id == draftId }?.let {
            created?.let { input -> DraftInputImage(input.orientedImagePng, input.width, input.height) }
        }
        override fun readInputAssets(draftId: DraftId): DraftInputAssets? = null
        override fun readConfirmedMask(draftId: DraftId): ByteArray? = null
        override fun findById(draftId: DraftId): DraftRecord? = record?.takeIf { it.id == draftId }
        override fun updateAnnotation(draftId: DraftId, annotation: String?): DraftRecord {
            val normalized = InputImageAnnotation.normalize(annotation)
            val current = record?.takeIf { it.id == draftId } ?: throw NoSuchElementException()
            return current.copy(annotation = normalized).also { record = it }
        }
        override fun currentDraftId(): DraftId? = current
        override fun findConfirmedJobId(draftId: DraftId): JobId? = null
        override fun reserveConfirmationJobId(draftId: DraftId, proposedJobId: JobId): JobId = error("not used")
        override fun recordConfirmedJobId(draftId: DraftId, jobId: JobId) = error("not used")
        override fun deleteConfirmedDraft(draftId: DraftId, jobId: JobId) = error("not used")
        override fun delete(draftId: DraftId) = error("not used")
    }
}
