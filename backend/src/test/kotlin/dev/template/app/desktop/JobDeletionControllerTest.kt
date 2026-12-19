package dev.template.app.desktop

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordJobInput
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.JobFileWriteCoordinator
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import org.springframework.http.HttpHeaders
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders

class JobDeletionControllerTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `同一オリジンから明示削除し成功応答は使用しないキャッシュを指定する`() {
        val fixture = fixture()
        val origin = fixture.lifecycle.status()!!.backendAddress

        fixture.mvc.perform(delete("/api/jobs/${fixture.jobId.value}").header(HttpHeaders.ORIGIN, origin))
            .andExpect(status().isNoContent)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))

        org.junit.jupiter.api.Assertions.assertNull(fixture.store.findById(fixture.jobId))
    }

    @Test
    fun `別オリジンと停止未確認の実行では削除せず理由を返す`() {
        val fixture = fixture()
        fixture.mvc.perform(
            delete("/api/jobs/${fixture.jobId.value}").header(HttpHeaders.ORIGIN, "http://other.example")
        ).andExpect(status().isForbidden)
            .andExpect(jsonPath("$.reason").value("same_origin_required"))

        StartJobExecution(fixture.store, fixture.store, fixture.writes) { ExecutionId(uuid(4)) }
            .execute(fixture.jobId, ProcessingKind("generation"), null)
        fixture.mvc.perform(
            delete("/api/jobs/${fixture.jobId.value}")
                .header(HttpHeaders.ORIGIN, fixture.lifecycle.status()!!.backendAddress)
        ).andExpect(status().isConflict)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(jsonPath("$.reason").value("execution_stop_unconfirmed"))

        org.junit.jupiter.api.Assertions.assertNotNull(fixture.store.findById(fixture.jobId))
    }

    @Test
    fun `存在しないジョブは404`() {
        val fixture = fixture()
        fixture.mvc.perform(
            delete("/api/jobs/${uuid(999)}")
                .header(HttpHeaders.ORIGIN, fixture.lifecycle.status()!!.backendAddress)
        ).andExpect(status().isNotFound)
            .andExpect(jsonPath("$.reason").value("job_not_found"))
    }

    private fun fixture(): Fixture {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobId = JobId(uuid(1))
        RecordJobInput(store, writes).execute(JobInput(ImageReference("image"), ConfirmedMaskReference("mask"), null), jobId)
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter {
            object : OwnedWorker {
                override val port = 43218
                override fun stop() = dev.template.app.worker.WorkerStopResult.STOPPED
                override fun release() = Unit
            }
        }).also { it.start(43217) }
        val deletion = dev.template.app.job.DeleteJob(store, store, store, writes)
        return Fixture(
            store,
            writes,
            jobId,
            lifecycle,
            MockMvcBuilders.standaloneSetup(JobDeletionController(deletion, lifecycle)).build()
        )
    }

    private fun uuid(number: Int) =
        UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")

    private data class Fixture(
        val store: FileSystemJobStore,
        val writes: JobWriteCoordinator,
        val jobId: JobId,
        val lifecycle: DesktopAppLifecycle,
        val mvc: MockMvc
    )
}
