package dev.template.app.desktop

import dev.template.app.job.ConfirmDraftMask
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.CreateReeditDraft
import dev.template.app.job.ExecutionId
import dev.template.app.job.GetJobDisplayState
import dev.template.app.job.GetJobList
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobInputAssets
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.StartGenerationExecution
import dev.template.app.job.StartJobExecution
import dev.template.app.preprocessing.DraftMaskCandidateService
import dev.template.app.preprocessing.PrepareGeneratedInput
import dev.template.app.preprocessing.PrepareStoredJobGenerationInput
import dev.template.app.storage.DraftFileWriteCoordinator
import dev.template.app.storage.FileSystemDraftStore
import dev.template.app.storage.FileSystemJobInputAssetStore
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.JobFileWriteCoordinator
import dev.template.app.worker.WorkerExecutionRequest
import dev.template.app.worker.WorkerExecutionSnapshot
import dev.template.app.worker.WorkerExecutionState
import dev.template.app.worker.WorkerExecutionWorkspaces
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerStopResult
import dev.template.app.worker.WorkerSubmission
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.nio.file.Path
import java.time.Clock
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.UUID
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import org.springframework.http.HttpHeaders
import org.springframework.http.MediaType
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.content
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders
import tools.jackson.module.kotlin.jacksonObjectMapper

class JobListSelectionFlowIntegrationTest {
    @org.junit.jupiter.api.io.TempDir
    lateinit var temp: Path

    @Test
    fun `過去ジョブ一覧から再編集し別入力の新規ジョブで生成を開始する`() {
        val clock = MutableClock(Instant.parse("2026-01-01T00:00:00Z"))
        val jobWrites = JobFileWriteCoordinator(temp)
        val draftWrites = DraftFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, jobWrites, draftWrites = draftWrites, clock = clock)
        val inputAssets = FileSystemJobInputAssetStore(temp, store, jobWrites)
        val drafts = FileSystemDraftStore(temp, store, inputAssets, draftWrites)
        val sourceJobId = JobId(UUID.fromString("00000000-0000-0000-0000-000000000501"))
        val sourceJob = RecordJobInput(store, jobWrites) { sourceJobId }.execute(
            JobInput(ImageReference("source-image"), ConfirmedMaskReference("source-mask"), "元ジョブの注記")
        )
        val sourceMask = grayMask(255, 0)
        inputAssets.storeForJob(
            sourceJob.id,
            JobInputAssets(
                originalFile = byteArrayOf(1, 2, 3),
                orientedImagePng = rgbImage(),
                confirmedMaskPng = sourceMask,
                width = 2,
                height = 1
            )
        )

        val displayState = GetJobDisplayState(store, store, store)
        val worker = RunningWorker()
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter { worker })
        val origin = lifecycle.start(43217).backendAddress
        val workspaces = WorkerExecutionWorkspaces(temp)
        val candidateService = DraftMaskCandidateService(
            drafts,
            draftWrites,
            workspaces,
            lifecycle,
            jacksonObjectMapper()
        )
        val newJobId = JobId(UUID.fromString("00000000-0000-0000-0000-000000000502"))
        val confirmDraft = ConfirmDraftMask(
            drafts,
            RecordJobInput(store, jobWrites),
            inputAssets,
            store,
            store,
            draftWrites,
            nextConfirmationJobId = { newJobId }
        )
        val createReeditDraft = CreateReeditDraft(drafts, jobWrites) { id -> displayState.execute(id) }
        val generation = StartGenerationExecution(
            jobs = store,
            executions = store,
            prepareInput = { id ->
                PrepareStoredJobGenerationInput(
                    store,
                    inputAssets,
                    PrepareGeneratedInput(store),
                    store
                ).execute(id)
            },
            startExecution = StartJobExecution(store, store, jobWrites),
            outcomes = RecordExecutionOutcome(store, jobWrites),
            workspaces = workspaces,
            worker = lifecycle,
            writes = jobWrites,
            finalizeOutput = { _, _ -> error("この確認ではワーカーの生成完了を扱わない") }
        )
        val mvc: MockMvc = MockMvcBuilders.standaloneSetup(
            JobInputController(store, inputAssets, GetJobList(store, displayState)),
            DraftFromJobController(createReeditDraft, lifecycle),
            DraftMaskEditingController(drafts, draftWrites, store, candidateService, confirmDraft, lifecycle),
            GenerationExecutionController(generation, lifecycle)
        ).build()

        val initialList = mvc.perform(get("/api/jobs"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andReturn()
            .response
            .contentAsString
            .let { jacksonObjectMapper().readValue(it, JobListResponse::class.java) }
        assertEquals(listOf(sourceJobId.value.toString()), initialList.jobs.map { it.jobId })

        mvc.perform(get("/api/jobs/${sourceJobId.value}/input"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(content().string(org.hamcrest.Matchers.containsString("元ジョブの注記")))

        val draftResponse = mvc.perform(
            post("/api/drafts/from-job/${sourceJobId.value}")
                .header(HttpHeaders.ORIGIN, origin)
        ).andExpect(status().isCreated)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andReturn()
            .response
            .contentAsString
            .let { jacksonObjectMapper().readValue(it, DraftImageCreatedResponse::class.java) }

        clock.current = Instant.parse("2026-01-02T00:00:00Z")
        val editedMask = grayMask(255, 128)
        val confirmed = mvc.perform(
            post("/api/drafts/${draftResponse.draftId}/confirm")
                .header(HttpHeaders.ORIGIN, origin)
                .contentType(MediaType.IMAGE_PNG)
                .content(editedMask)
        ).andExpect(status().isCreated)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andReturn()
            .response
            .contentAsString
            .let { jacksonObjectMapper().readValue(it, ConfirmDraftResponse::class.java) }

        assertEquals(newJobId.value.toString(), confirmed.jobId)
        assertNotEquals(sourceJobId, newJobId)
        assertEquals(sourceJob, store.findById(sourceJobId))
        assertContentEquals(sourceMask, inputAssets.findByJobId(sourceJobId)?.confirmedMaskPng)
        val newJob = assertNotNull(store.findById(newJobId))
        assertNotEquals(sourceJob.input, newJob.input)
        assertContentEquals(editedMask, inputAssets.findByJobId(newJobId)?.confirmedMaskPng)

        val orderedList = mvc.perform(get("/api/jobs"))
            .andExpect(status().isOk)
            .andReturn()
            .response
            .contentAsString
            .let { jacksonObjectMapper().readValue(it, JobListResponse::class.java) }
        assertEquals(listOf(newJobId.value.toString(), sourceJobId.value.toString()), orderedList.jobs.map { it.jobId })

        val executionId = ExecutionId(UUID.fromString("00000000-0000-0000-0000-000000000503"))
        mvc.perform(
            post("/api/jobs/${newJobId.value}/generation")
                .header(HttpHeaders.ORIGIN, origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"executionId":"${executionId.value}"}""")
        ).andExpect(status().isAccepted)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))

        val createdExecution = assertNotNull(store.findExecutionById(executionId))
        assertEquals(newJobId, createdExecution.jobId)
        assertEquals(newJob.input, createdExecution.input)
        assertEquals(emptyList(), store.findExecutionsByJobId(sourceJobId))

        val afterStart = mvc.perform(get("/api/jobs"))
            .andExpect(status().isOk)
            .andReturn()
            .response
            .contentAsString
            .let { jacksonObjectMapper().readValue(it, JobListResponse::class.java) }
        assertEquals("RUNNING", afterStart.jobs.first().currentExecutionStatus)
        assertEquals(sourceJobId.value.toString(), afterStart.jobs.last().jobId)
    }

    private fun rgbImage(): ByteArray {
        val image = BufferedImage(2, 1, BufferedImage.TYPE_INT_RGB)
        image.setRGB(0, 0, 0xff336699.toInt())
        image.setRGB(1, 0, 0xff99aabb.toInt())
        return ByteArrayOutputStream().use { output ->
            check(ImageIO.write(image, "png", output))
            output.toByteArray()
        }
    }

    private fun grayMask(first: Int, second: Int): ByteArray {
        val image = BufferedImage(2, 1, BufferedImage.TYPE_BYTE_GRAY)
        image.raster.setSample(0, 0, 0, first)
        image.raster.setSample(1, 0, 0, second)
        return ByteArrayOutputStream().use { output ->
            check(ImageIO.write(image, "png", output))
            output.toByteArray()
        }
    }

    private class MutableClock(var current: Instant) : Clock() {
        override fun getZone(): ZoneId = ZoneOffset.UTC
        override fun withZone(zone: ZoneId): Clock = this
        override fun instant(): Instant = current
    }

    private class RunningWorker : OwnedWorker {
        override val port: Int = 43218
        private val snapshots = mutableMapOf<ExecutionId, WorkerExecutionSnapshot>()

        override fun stop() = WorkerStopResult.STOPPED
        override fun release() = Unit

        override fun submitExecution(request: WorkerExecutionRequest): WorkerSubmission {
            val snapshot = WorkerExecutionSnapshot(request.executionId, WorkerExecutionState.RUNNING)
            snapshots[request.executionId] = snapshot
            return WorkerSubmission.Accepted(snapshot)
        }

        override fun inquireExecution(executionId: ExecutionId): WorkerInquiry =
            snapshots[executionId]?.let(WorkerInquiry::Found) ?: WorkerInquiry.Unavailable(executionId)
    }
}
