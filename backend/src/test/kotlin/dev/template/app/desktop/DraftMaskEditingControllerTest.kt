package dev.template.app.desktop

import dev.template.app.job.ConfirmDraftMask
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.DiscardUnstartedJob
import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.DraftInputAssets
import dev.template.app.job.DraftInputImage
import dev.template.app.job.DraftMaskStateRepository
import dev.template.app.job.DraftMaskStateRestoreResult
import dev.template.app.job.DraftRecord
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.ExecutionId
import dev.template.app.job.ImageReference
import dev.template.app.job.InputImageAnnotation
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobInputAssets
import dev.template.app.job.JobRecord
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.NoOpDraftWriteCoordinator
import dev.template.app.job.NoOpJobWriteCoordinator
import dev.template.app.job.RecordJobInput
import dev.template.app.preprocessing.DraftMaskCandidateService
import dev.template.app.preprocessing.MaskCandidatePoints
import dev.template.app.worker.WorkerExecutionGateway
import dev.template.app.worker.WorkerExecutionRequest
import dev.template.app.worker.WorkerExecutionSnapshot
import dev.template.app.worker.WorkerExecutionState
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerSubmission
import dev.template.app.worker.WorkerStopResult
import dev.template.app.worker.WorkerExecutionWorkspaces
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import org.springframework.http.HttpHeaders
import org.springframework.http.MediaType
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.content
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders
import org.junit.jupiter.api.io.TempDir
import tools.jackson.module.kotlin.jacksonObjectMapper

class DraftMaskEditingControllerTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `同一オリジンAPIでマスク状態を保存し三状態を区別して復元する`() {
        val fixture = fixture()
        val bytes = png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 6)

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/mask-state")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(bytes)
        ).andExpect(status().isNoContent)

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-state"))
            .andExpect(status().isOk)
            .andExpect(header().string("X-Draft-Mask-State", "restored"))
            .andExpect(header().string("X-Unsaved-Edits-May-Have-Been-Lost", "true"))

        val otherId = uuid(2)
        fixture.drafts.records[DraftId(otherId)] = fixture.drafts.records.getValue(DraftId(fixture.draftId)).copy(id = DraftId(otherId))
        fixture.mvc.perform(get("/api/drafts/$otherId/mask-state"))
            .andExpect(status().isNoContent)
            .andExpect(header().string("X-Draft-Mask-State", "no_saved_state"))

        fixture.maskStates.unrestorable = true
        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-state"))
            .andExpect(status().isConflict)
            .andExpect(header().string("X-Draft-Mask-State", "unrestorable"))
    }

    @Test
    fun `保存状態がない再編集下書きではコピー済み確定マスクを初期値として返す`() {
        val fixture = fixture()
        val draftId = DraftId(fixture.draftId)
        val confirmedMask = png(2, 1, BufferedImage.TYPE_BYTE_GRAY, sample = 90)
        fixture.drafts.records[draftId] =
            fixture.drafts.records.getValue(draftId).copy(
                confirmedMask = ConfirmedMaskReference("drafts/${draftId.value}/confirmed-mask.png")
            )
        fixture.drafts.confirmedMasks[draftId] = confirmedMask

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-state"))
            .andExpect(status().isOk)
            .andExpect(content().contentType(MediaType.IMAGE_PNG))
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(header().string("X-Draft-Mask-State", "confirmed_copy"))
            .andExpect(content().bytes(confirmedMask))
    }

    @Test
    fun `候補推定はDraftIdで受け付け同じExecutionIdを再照会する`() {
        val fixture = fixture()
        val accepted = fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/mask-candidates")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"includePoints":[[1,0]],"excludePoints":[]}""")
        ).andExpect(status().isAccepted)
            .andReturn().response.contentAsString
        val response = jacksonObjectMapper().readValue(accepted, MaskCandidateResponse::class.java)

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-candidates/${response.executionId}"))
            .andExpect(status().isOk)

        assertEquals(1, fixture.worker.requests.size)
        assertTrue(fixture.worker.requests.single().operationConditions.getValue("includePoints").contains("[1,0]"))
        assertEquals(ExecutionId(UUID.fromString(response.executionId)), fixture.worker.requests.single().executionId)
    }

    @Test
    fun `候補の再照会で状態不明でも新しい実行を再送しない`() {
        val fixture = fixture()
        val accepted = fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/mask-candidates")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"includePoints":[[1,0]],"excludePoints":[]}""")
        ).andExpect(status().isAccepted)
            .andReturn().response.contentAsString
        val response = jacksonObjectMapper().readValue(accepted, MaskCandidateResponse::class.java)
        fixture.worker.inquiryOverride = WorkerInquiry.Unavailable(ExecutionId(UUID.fromString(response.executionId)))

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-candidates/${response.executionId}"))
            .andExpect(status().isOk)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"state\":\"unknown\"")))

        assertEquals(1, fixture.worker.requests.size)
    }

    @Test
    fun `成功した候補PNGをDraftIdと実行IDで取得する`() {
        val fixture = fixture()
        fixture.worker.completeCandidates = true
        val image = png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 7)
        fixture.worker.candidateImage = image
        val accepted = fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/mask-candidates")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"includePoints":[[1,0]],"excludePoints":[]}""")
        ).andExpect(status().isAccepted)
            .andReturn().response.contentAsString
        val response = jacksonObjectMapper().readValue(accepted, MaskCandidateResponse::class.java)

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-candidates/${response.executionId}/image"))
            .andExpect(status().isOk)
            .andExpect(content().contentType(MediaType.IMAGE_PNG))
            .andExpect(content().bytes(image))
    }

    @Test
    fun `未完了の候補画像照会はJSONで再照会状態を返す`() {
        val fixture = fixture()
        val accepted = fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/mask-candidates")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"includePoints":[[1,0]],"excludePoints":[]}""")
        ).andExpect(status().isAccepted)
            .andReturn().response.contentAsString
        val response = jacksonObjectMapper().readValue(accepted, MaskCandidateResponse::class.java)

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-candidates/${response.executionId}/image"))
            .andExpect(status().isAccepted)
            .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"state\":\"running\"")))
    }

    @Test
    fun `空の確定マスクをAPIが拒否し下書きを保つ`() {
        val fixture = fixture()
        fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/confirm")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 0))
        ).andExpect(status().isBadRequest)

        assertNotNull(fixture.drafts.findById(DraftId(fixture.draftId)))
        assertTrue(fixture.jobs.records.isEmpty())
    }

    @Test
    fun `確定前のDraftId照会は未確定を返す`() {
        val fixture = fixture()

        val responseBody = fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/confirmation"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andReturn().response.contentAsString

        assertEquals(
            DraftConfirmationResponse(state = "unconfirmed", jobId = null),
            jacksonObjectMapper().readValue(responseBody, DraftConfirmationResponse::class.java)
        )
    }

    @Test
    fun `下書き説明を同一オリジンAPIで保存して読み戻し空白のみを説明なしにする`() {
        val fixture = fixture()

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/annotation")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"annotation":"右側の画像です。\n裏面を見てください。"}""")
        ).andExpect(status().isOk)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("右側の画像です")))

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/annotation"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(content().string(org.hamcrest.Matchers.containsString("裏面を見てください")))

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/annotation")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"annotation":"  "}""")
        ).andExpect(status().isOk)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"annotation\":null")))
    }

    @Test
    fun `500コードポイントを超える下書き説明を拒否する`() {
        val fixture = fixture()
        val long = "😀".repeat(501)
        val encoded = jacksonObjectMapper().writeValueAsString(mapOf("annotation" to long))

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/annotation")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content(encoded)
        ).andExpect(status().isBadRequest)

        assertEquals(null, fixture.drafts.findById(DraftId(fixture.draftId))?.annotation)
    }

    @Test
    fun `下書き説明の変更APIは別オリジンから拒否する`() {
        val fixture = fixture()
        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/annotation")
                .header(HttpHeaders.ORIGIN, "http://evil.example")
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"annotation":"note"}""")
        ).andExpect(status().isForbidden)
    }

    @Test
    fun `下書き削除後もDraftIdから確定済みJobIdを照会できる`() {
        val fixture = fixture()
        fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/confirm")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 5))
        ).andExpect(status().isCreated)

        assertEquals(null, fixture.drafts.findById(DraftId(fixture.draftId)))
        val responseBody = fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/confirmation"))
            .andExpect(status().isOk)
            .andReturn().response.contentAsString

        assertEquals(
            DraftConfirmationResponse(state = "confirmed", jobId = JobId(uuid(60)).value.toString()),
            jacksonObjectMapper().readValue(responseBody, DraftConfirmationResponse::class.java)
        )
    }

    @Test
    fun `編集状態APIは寸法不一致とカラーPNGを拒否する`() {
        val fixture = fixture()

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/mask-state")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(png(1, 1, BufferedImage.TYPE_BYTE_GRAY, 1))
        ).andExpect(status().isBadRequest)

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/mask-state")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(png(2, 1, BufferedImage.TYPE_INT_RGB, 1))
        ).andExpect(status().isBadRequest)

        fixture.mvc.perform(get("/api/drafts/${fixture.draftId}/mask-state"))
            .andExpect(status().isNoContent)
    }

    @Test
    fun `確認成功時にジョブIDを返してDraftIdを削除する`() {
        val fixture = fixture()
        fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/confirm")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 3))
        ).andExpect(status().isCreated)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"cleanupPending\":false")))

        assertEquals(1, fixture.jobs.records.size)
        assertEquals(null, fixture.drafts.findById(DraftId(fixture.draftId)))
        assertEquals(JobId(uuid(60)), fixture.drafts.findConfirmedJobId(DraftId(fixture.draftId)))
    }

    @Test
    fun `後片付け失敗を成功と返しDraftIdの再要求で後片付けを完了する`() {
        val fixture = fixture()
        fixture.drafts.failCleanupOnce = true
        val firstBody = fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/confirm")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 4))
        ).andExpect(status().isCreated)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"cleanupPending\":true")))
            .andReturn().response.contentAsString
        val first = jacksonObjectMapper().readValue(firstBody, ConfirmDraftResponse::class.java)

        val retryBody = fixture.mvc.perform(
            post("/api/drafts/${fixture.draftId}/confirm")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(byteArrayOf(1))
        ).andExpect(status().isOk)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"cleanupPending\":false")))
            .andReturn().response.contentAsString
        val retry = jacksonObjectMapper().readValue(retryBody, ConfirmDraftResponse::class.java)

        assertEquals(first.jobId, retry.jobId)
        assertEquals(1, fixture.jobs.records.size)
    }

    @Test
    fun `変更系APIは別オリジンから拒否する`() {
        val fixture = fixture()

        fixture.mvc.perform(
            put("/api/drafts/${fixture.draftId}/mask-state")
                .header(HttpHeaders.ORIGIN, "http://evil.example")
                .contentType(MediaType.IMAGE_PNG)
                .content(png(2, 1, BufferedImage.TYPE_BYTE_GRAY, 1))
        ).andExpect(status().isForbidden)
    }

    private fun fixture(): Fixture {
        val draftId = uuid(1)
        val drafts = MemoryDraftRepository()
        val draft = DraftRecord(
            DraftId(draftId),
            ImageReference("drafts/$draftId/original.bin"),
            null,
            2,
            1
        )
        drafts.records[draft.id] = draft
        drafts.assets[draft.id] = DraftInputAssets(byteArrayOf(4, 5), png(2, 1, BufferedImage.TYPE_INT_RGB), 2, 1)
        val jobs = MemoryJobRepository()
        val assetRepository = MemoryJobInputAssets(jobs)
        val states = MemoryMaskStateRepository(drafts)
        val worker = FakeWorker()
        val workerLifecycle = DesktopAppLifecycle(OwnedWorkerStarter { worker })
        val origin = workerLifecycle.start(43127).backendAddress
        val controller = DraftMaskEditingController(
            drafts,
            NoOpDraftWriteCoordinator,
            states,
            DraftMaskCandidateService(drafts, NoOpDraftWriteCoordinator, WorkerExecutionWorkspaces(temp), workerLifecycle, jacksonObjectMapper(), { ExecutionId(uuid(50)) }),
            ConfirmDraftMask(
                drafts,
                RecordJobInput(jobs, NoOpJobWriteCoordinator),
                assetRepository,
                jobs,
                DiscardUnstartedJob { id -> jobs.records.remove(id) },
                NoOpDraftWriteCoordinator,
                nextConfirmationJobId = { JobId(uuid(60)) }
            ),
            workerLifecycle
        )
        return Fixture(draftId, origin, drafts, states, jobs, worker, MockMvcBuilders.standaloneSetup(controller).build())
    }

    private class MemoryDraftRepository : DraftRepository {
        val records = mutableMapOf<DraftId, DraftRecord>()
        val assets = mutableMapOf<DraftId, DraftInputAssets>()
        val confirmedMasks = mutableMapOf<DraftId, ByteArray>()
        val confirmations = mutableMapOf<DraftId, JobId>()
        val pendingConfirmations = mutableMapOf<DraftId, JobId>()
        var failCleanupOnce = false
        override fun createFromImage(image: DraftImageImport): DraftRecord = error("not used")
        override fun createFromJob(jobId: JobId): DraftRecord = error("not used")
        override fun readInputImage(draftId: DraftId) = assets[draftId]?.let { DraftInputImage(it.orientedImagePng, it.width, it.height) }
        override fun readInputAssets(draftId: DraftId) = assets[draftId]
        override fun readConfirmedMask(draftId: DraftId): ByteArray? = confirmedMasks[draftId]?.copyOf()
        override fun findById(draftId: DraftId) = records[draftId]
        override fun updateAnnotation(draftId: DraftId, annotation: String?): DraftRecord {
            val normalized = InputImageAnnotation.normalize(annotation)
            val record = records[draftId] ?: throw NoSuchElementException()
            return record.copy(annotation = normalized).also { records[draftId] = it }
        }
        override fun currentDraftId(): DraftId? = null
        override fun findConfirmedJobId(draftId: DraftId) = confirmations[draftId] ?: records[draftId]?.confirmedJobId
        override fun reserveConfirmationJobId(draftId: DraftId, proposedJobId: JobId) =
            confirmations[draftId] ?: pendingConfirmations.getOrPut(draftId) { proposedJobId }
        override fun recordConfirmedJobId(draftId: DraftId, jobId: JobId) {
            val record = records[draftId] ?: throw NoSuchElementException()
            require(record.confirmedJobId == null || record.confirmedJobId == jobId)
            records[draftId] = record.copy(confirmedJobId = jobId)
            pendingConfirmations.remove(draftId)
        }
        override fun deleteConfirmedDraft(draftId: DraftId, jobId: JobId) {
            require(findConfirmedJobId(draftId) == jobId)
            if (failCleanupOnce) {
                failCleanupOnce = false
                throw java.io.IOException("cleanup temporarily unavailable")
            }
            confirmations[draftId] = jobId
            delete(draftId)
        }
        override fun delete(draftId: DraftId) {
            records.remove(draftId)
            assets.remove(draftId)
            confirmedMasks.remove(draftId)
        }
    }

    private class MemoryMaskStateRepository(private val drafts: DraftRepository) : DraftMaskStateRepository {
        private val states = mutableMapOf<DraftId, ByteArray>()
        var unrestorable = false
        override fun saveDraftMaskState(draftId: DraftId, bytes: ByteArray) {
            check(drafts.findById(draftId) != null)
            states[draftId] = bytes.copyOf()
        }
        override fun restoreDraftMaskState(draftId: DraftId): DraftMaskStateRestoreResult = when {
            drafts.findById(draftId) == null -> throw NoSuchElementException()
            unrestorable -> DraftMaskStateRestoreResult.Unrestorable
            states[draftId] == null -> DraftMaskStateRestoreResult.NoSavedState
            else -> DraftMaskStateRestoreResult.Restored(states.getValue(draftId))
        }
    }

    private class MemoryJobRepository : JobRepository {
        val records = mutableMapOf<JobId, JobRecord>()
        override fun save(job: JobRecord) { records[job.id] = job }
        override fun findById(id: JobId) = records[id]
    }

    private class MemoryJobInputAssets(private val jobs: MemoryJobRepository) : JobInputAssetRepository {
        override fun storeForJob(jobId: JobId, assets: JobInputAssets): JobRecord {
            val current = jobs.findById(jobId) ?: error("job missing")
            val base = "jobs/${jobId.value}/input-assets/test"
            val updated = current.copy(input = current.input.copy(
                image = ImageReference("$base/original.bin"),
                confirmedMask = ConfirmedMaskReference("$base/confirmed-mask.png")
            ))
            jobs.save(updated)
            storedAssets[jobId] = assets
            return updated
        }
        override fun findByJobId(jobId: JobId) = storedAssets[jobId]
        private val storedAssets = mutableMapOf<JobId, JobInputAssets>()
    }

    private class FakeWorker : OwnedWorker {
        override val port = 43128
        val requests = mutableListOf<WorkerExecutionRequest>()
        var inquiryOverride: WorkerInquiry? = null
        var completeCandidates = false
        var candidateImage = byteArrayOf()
        private var current: WorkerExecutionSnapshot? = null
        override fun stop() = WorkerStopResult.STOPPED
        override fun release() = Unit
        override fun submitExecution(request: WorkerExecutionRequest): WorkerSubmission {
            requests += request
            val snapshot = if (completeCandidates) {
                val imagePath = request.workspaceDirectory.resolve("outputs/candidate.png")
                Files.write(imagePath, candidateImage)
                WorkerExecutionSnapshot(
                    request.executionId,
                    WorkerExecutionState.SUCCEEDED,
                    outputReferences = listOf("outputs/candidate.png")
                )
            } else {
                WorkerExecutionSnapshot(request.executionId, WorkerExecutionState.RUNNING)
            }
            current = snapshot
            return WorkerSubmission.Accepted(snapshot)
        }
        override fun inquireExecution(executionId: ExecutionId): WorkerInquiry =
            inquiryOverride ?: current?.takeIf { it.executionId == executionId }?.let(WorkerInquiry::Found)
                ?: WorkerInquiry.Unavailable(executionId)
    }

    private data class Fixture(
        val draftId: UUID,
        val origin: String,
        val drafts: MemoryDraftRepository,
        val maskStates: MemoryMaskStateRepository,
        val jobs: MemoryJobRepository,
        val worker: FakeWorker,
        val mvc: MockMvc
    )

    private fun png(width: Int, height: Int, type: Int, sample: Int = 0): ByteArray {
        val image = BufferedImage(width, height, type)
        if (type == BufferedImage.TYPE_BYTE_GRAY) {
            for (y in 0 until height) for (x in 0 until width) image.raster.setSample(x, y, 0, sample)
        }
        return ByteArrayOutputStream().use { out ->
            assertTrue(ImageIO.write(image, "png", out))
            out.toByteArray()
        }
    }

    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
