package dev.template.app.desktop

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.GenerationExecutionUseCase
import dev.template.app.job.GenerationStartRejected
import dev.template.app.job.ImageReference
import dev.template.app.job.JobExecution
import dev.template.app.job.JobId
import dev.template.app.job.JobInputSnapshot
import dev.template.app.job.JobRecord
import dev.template.app.job.ProcessingKind
import dev.template.app.worker.WorkerStopResult
import java.util.UUID
import kotlin.test.Test
import org.springframework.http.HttpHeaders
import org.springframework.http.MediaType
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.content
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders

class GenerationExecutionControllerTest {
    @Test
    fun `同一オリジンから受付と実行ID照会を行う`() {
        val fixture = fixture()
        val requestId = fixture.execution.id.value.toString()

        fixture.mvc.perform(
            post("/api/jobs/${fixture.jobId.value}/generation")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"executionId":"$requestId"}""")
        ).andExpect(status().isAccepted)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"executionId\":\"$requestId\"")))
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"state\":\"RUNNING\"")))

        fixture.mvc.perform(
            get("/api/jobs/${fixture.jobId.value}/executions/$requestId")
        ).andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"executionId\":\"$requestId\"")))
    }

    @Test
    fun `異なるオリジンと受付拒否は理由を持つ安全な応答にする`() {
        val fixture = fixture(reject = true)
        val requestId = fixture.execution.id.value.toString()

        fixture.mvc.perform(
            post("/api/jobs/${fixture.jobId.value}/generation")
                .header(HttpHeaders.ORIGIN, "http://127.0.0.1:49999")
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"executionId":"$requestId"}""")
        ).andExpect(status().isForbidden)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))

        fixture.mvc.perform(
            post("/api/jobs/${fixture.jobId.value}/generation")
                .header(HttpHeaders.ORIGIN, fixture.origin)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""{"executionId":"$requestId"}""")
        ).andExpect(status().isConflict)
            .andExpect(content().string(org.hamcrest.Matchers.containsString("\"reason\":\"job_execution_active\"")))
    }

    private fun fixture(reject: Boolean = false): Fixture {
        val jobId = JobId(UUID(0, 701))
        val job = JobRecord(
            jobId,
            JobInputSnapshot(ImageReference("image"), ConfirmedMaskReference("mask"), null)
        )
        val execution = JobExecution.start(
            ExecutionId(UUID(0, 702)),
            job,
            ProcessingKind("generation"),
            inputVersionId = null
        )
        val useCase = object : GenerationExecutionUseCase {
            override fun start(jobId: JobId, executionId: ExecutionId): JobExecution {
                if (reject) throw GenerationStartRejected("job_execution_active")
                return execution
            }

            override fun get(jobId: JobId, executionId: ExecutionId): JobExecution = execution
        }
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter {
            object : OwnedWorker {
                override val port = 43218
                override fun stop() = WorkerStopResult.STOPPED
                override fun release() = Unit
            }
        })
        val origin = lifecycle.start(43217).backendAddress
        return Fixture(
            jobId,
            execution,
            origin,
            MockMvcBuilders.standaloneSetup(GenerationExecutionController(useCase, lifecycle)).build()
        )
    }

    private data class Fixture(
        val jobId: JobId,
        val execution: JobExecution,
        val origin: String,
        val mvc: MockMvc
    )
}
