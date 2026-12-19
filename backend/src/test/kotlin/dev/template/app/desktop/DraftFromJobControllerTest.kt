package dev.template.app.desktop

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.CreateReeditDraft
import dev.template.app.job.CurrentExecutionDisplay
import dev.template.app.job.CurrentExecutionStatus
import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.DraftInputAssets
import dev.template.app.job.DraftInputImage
import dev.template.app.job.DraftRecord
import dev.template.app.job.DraftRepository
import dev.template.app.job.ExecutionId
import dev.template.app.job.ImageReference
import dev.template.app.job.JobDisplayState
import dev.template.app.job.JobId
import dev.template.app.job.NoOpJobWriteCoordinator
import dev.template.app.job.ResultId
import dev.template.app.worker.WorkerExecutionRequest
import dev.template.app.worker.WorkerStopResult
import org.junit.jupiter.api.Test
import org.springframework.http.HttpHeaders
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.content
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders
import java.util.UUID
import kotlin.test.assertEquals
import kotlin.test.assertNull

class DraftFromJobControllerTest {
    @Test
    fun `マスク確定直後で結果版がないジョブから独立した下書きを作りキャッシュしない`() {
        val sourceJobId = JobId(draftFromJobUuid(1))
        val drafts = MemoryDraftRepository()
        val fixture = fixture(drafts) { jobId ->
            assertEquals(sourceJobId, jobId)
            JobDisplayState(
                currentExecution = null,
                hasAvailableResults = false,
                latestExecutionProblem = null,
                currentVersionId = null
            )
        }

        fixture.mvc.perform(
            post("/api/drafts/from-job/${sourceJobId.value}")
                .header(HttpHeaders.ORIGIN, fixture.origin)
        ).andExpect(status().isCreated)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(
                content().string(
                    org.hamcrest.Matchers.containsString(
                        "\"draftId\":\"00000000-0000-0000-0000-000000000003\""
                    )
                )
            )
            .andExpect(
                content().string(
                    org.hamcrest.Matchers.containsString(
                        "\"inputImageUrl\":\"/api/drafts/00000000-0000-0000-0000-000000000003/input-image\""
                    )
                )
            )

        assertEquals(sourceJobId, drafts.createdFrom)
        assertEquals(JobId(draftFromJobUuid(1)), sourceJobId)
    }

    @Test
    fun `同一オリジン以外からの再編集要求を拒否する`() {
        val drafts = MemoryDraftRepository()
        val fixture = fixture(drafts) {
            JobDisplayState(null, true, null, ResultId(draftFromJobUuid(2)))
        }

        fixture.mvc.perform(
            post("/api/drafts/from-job/${draftFromJobUuid(1)}")
                .header(HttpHeaders.ORIGIN, "http://127.0.0.1:49999")
        ).andExpect(status().isForbidden)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))

        assertNull(drafts.createdFrom)
    }

    @Test
    fun `実行中確認不能追跡不能なジョブを拒否する`() {
        val statuses = listOf(
            CurrentExecutionStatus.RUNNING,
            CurrentExecutionStatus.OUTCOME_UNKNOWN,
            CurrentExecutionStatus.UNTRACKABLE
        )
        for (executionStatus in statuses) {
            val drafts = MemoryDraftRepository()
            val fixture = fixture(drafts) {
                JobDisplayState(
                    currentExecution = CurrentExecutionDisplay(
                        ExecutionId(draftFromJobUuid(3)),
                        "generation",
                        executionStatus,
                        cancellationRequested = false
                    ),
                    hasAvailableResults = true,
                    latestExecutionProblem = null,
                    currentVersionId = ResultId(draftFromJobUuid(2))
                )
            }

            fixture.mvc.perform(
                post("/api/drafts/from-job/${draftFromJobUuid(1)}")
                    .header(HttpHeaders.ORIGIN, fixture.origin)
            ).andExpect(status().isConflict)
                .andExpect(content().string(org.hamcrest.Matchers.containsString("job_execution_active")))

            assertNull(drafts.createdFrom)
        }
    }

    @Test
    fun `状態が一意に確認できないジョブを拒否する`() {
        val drafts = MemoryDraftRepository()
        val fixture = fixture(drafts) { throw IllegalStateException("ambiguous executions") }

        fixture.mvc.perform(
            post("/api/drafts/from-job/${draftFromJobUuid(1)}")
                .header(HttpHeaders.ORIGIN, fixture.origin)
        ).andExpect(status().isConflict)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("job_execution_state_unavailable")))

        assertNull(drafts.createdFrom)
    }

    @Test
    fun `存在しないジョブと欠落・破損したコピー元入力を区別する`() {
        val unknownDrafts = MemoryDraftRepository()
        val unknown = fixture(unknownDrafts) { throw NoSuchElementException("missing job") }
        unknown.mvc.perform(
            post("/api/drafts/from-job/${draftFromJobUuid(1)}")
                .header(HttpHeaders.ORIGIN, unknown.origin)
        ).andExpect(status().isNotFound)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("job_not_found")))

        val missingAssets = MemoryDraftRepository().apply { sourceInputMissing = true }
        val missing = fixture(missingAssets) { JobDisplayState(null, false, null, null) }
        missing.mvc.perform(
            post("/api/drafts/from-job/${draftFromJobUuid(1)}")
                .header(HttpHeaders.ORIGIN, missing.origin)
        ).andExpect(status().isConflict)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("source_input_unavailable")))

        val corruptAssets = MemoryDraftRepository().apply {
            sourceInputFailure = java.io.IOException("confirmed-mask.png is unreadable")
        }
        val corrupt = fixture(corruptAssets) { JobDisplayState(null, false, null, null) }
        corrupt.mvc.perform(
            post("/api/drafts/from-job/${draftFromJobUuid(1)}")
                .header(HttpHeaders.ORIGIN, corrupt.origin)
        ).andExpect(status().isConflict)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("source_input_unavailable")))
        assertNull(corruptAssets.createdFrom)
    }

    private fun fixture(
        drafts: MemoryDraftRepository,
        readState: (JobId) -> JobDisplayState
    ): Fixture {
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter {
            object : OwnedWorker {
                override val port = 43218
                override fun stop() = WorkerStopResult.STOPPED
                override fun release() = Unit
                override fun submitExecution(request: WorkerExecutionRequest) = error("not used")
                override fun inquireExecution(executionId: ExecutionId) = error("not used")
            }
        })
        val origin = lifecycle.start(43217).backendAddress
        val service = CreateReeditDraft(drafts, NoOpJobWriteCoordinator, readState)
        val controller = DraftFromJobController(service, lifecycle)
        return Fixture(origin, drafts, MockMvcBuilders.standaloneSetup(controller).build())
    }

    private data class Fixture(
        val origin: String,
        val drafts: MemoryDraftRepository,
        val mvc: MockMvc
    )

    private class MemoryDraftRepository : DraftRepository {
        var createdFrom: JobId? = null
        var sourceInputMissing = false
        var sourceInputFailure: Exception? = null

        override fun createFromImage(image: DraftImageImport): DraftRecord = error("not used")
        override fun createFromJob(jobId: JobId): DraftRecord {
            if (sourceInputMissing) throw NoSuchElementException("missing input assets")
            sourceInputFailure?.let { throw it }
            createdFrom = jobId
            return DraftRecord(
                DraftId(draftFromJobUuid(3)),
                ImageReference("drafts/${draftFromJobUuid(3)}/original.bin"),
                ConfirmedMaskReference("drafts/${draftFromJobUuid(3)}/confirmed-mask.png"),
                2,
                1,
                annotation = "source note"
            )
        }
        override fun readInputImage(draftId: DraftId): DraftInputImage? = null
        override fun readInputAssets(draftId: DraftId): DraftInputAssets? = null
        override fun readConfirmedMask(draftId: DraftId): ByteArray? = null
        override fun findById(draftId: DraftId): DraftRecord? = null
        override fun updateAnnotation(draftId: DraftId, annotation: String?): DraftRecord = error("not used")
        override fun currentDraftId(): DraftId? = null
        override fun findConfirmedJobId(draftId: DraftId): JobId? = null
        override fun reserveConfirmationJobId(draftId: DraftId, proposedJobId: JobId): JobId = error("not used")
        override fun recordConfirmedJobId(draftId: DraftId, jobId: JobId) = error("not used")
        override fun deleteConfirmedDraft(draftId: DraftId, jobId: JobId) = error("not used")
        override fun delete(draftId: DraftId) = error("not used")
    }

}

private fun draftFromJobUuid(number: Int) =
    UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
