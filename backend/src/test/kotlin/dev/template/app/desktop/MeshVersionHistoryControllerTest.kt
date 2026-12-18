package dev.template.app.desktop

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.GetCurrentMeshVersion
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.MeshVersionUndoRedo
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ResultId
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FileSystemResultFiles
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.storage.JobFileWriteCoordinator
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import org.springframework.http.HttpHeaders
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders
import kotlin.test.assertEquals

class MeshVersionHistoryControllerTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `現在版APIは112の永続選択記録を読み戻す`() {
        val fixture = fixture()
        fixture.mvc.perform(get("/api/jobs/${fixture.jobId.value}/current-version"))
            .andExpect(status().isOk)
            .andExpect(jsonPath("$.currentVersionId").value(org.hamcrest.Matchers.nullValue()))

        val root = fixture.createVersion(1, null)
        val child = fixture.createVersion(2, root)
        fixture.store.selectCurrentVersion(fixture.jobId, root)

        fixture.mvc.perform(get("/api/jobs/${fixture.jobId.value}/current-version"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(jsonPath("$.currentVersionId").value(root.value.toString()))

        fixture.store.selectCurrentVersion(fixture.jobId, child)
        fixture.mvc.perform(get("/api/jobs/${fixture.jobId.value}/current-version"))
            .andExpect(jsonPath("$.currentVersionId").value(child.value.toString()))
    }

    @Test
    fun `undoとredoは履歴契約を呼び現在版を返す`() {
        val fixture = fixture()
        val root = fixture.createVersion(3, null)
        val child = fixture.createVersion(4, root)
        val origin = fixture.lifecycle.status()!!.backendAddress

        fixture.mvc.perform(post("/api/jobs/${fixture.jobId.value}/undo").header(HttpHeaders.ORIGIN, origin))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(jsonPath("$.currentVersionId").value(root.value.toString()))
        assertEquals(root, fixture.store.findCurrentVersionByJobId(fixture.jobId))

        fixture.mvc.perform(post("/api/jobs/${fixture.jobId.value}/redo").header(HttpHeaders.ORIGIN, origin))
            .andExpect(status().isOk)
            .andExpect(jsonPath("$.currentVersionId").value(child.value.toString()))
        assertEquals(child, fixture.store.findCurrentVersionByJobId(fixture.jobId))
    }

    @Test
    fun `根版でのundoは理由付き409となり現在位置を変えない`() {
        val fixture = fixture()
        val root = fixture.createVersion(5, null)

        fixture.mvc.perform(
            post("/api/jobs/${fixture.jobId.value}/undo")
                .header(HttpHeaders.ORIGIN, fixture.lifecycle.status()!!.backendAddress)
        ).andExpect(status().isConflict)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(jsonPath("$.reason").value("no_undo_candidate"))

        assertEquals(root, fixture.store.findCurrentVersionByJobId(fixture.jobId))
    }

    @Test
    fun `undoとredoは別オリジンから実行できず未知ジョブは404`() {
        val fixture = fixture()
        fixture.createVersion(6, null)

        fixture.mvc.perform(
            post("/api/jobs/${fixture.jobId.value}/undo").header(HttpHeaders.ORIGIN, "http://other.example")
        ).andExpect(status().isForbidden)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(jsonPath("$.reason").value("same_origin_required"))

        fixture.mvc.perform(get("/api/jobs/${uuid(900)}/current-version"))
            .andExpect(status().isNotFound)
            .andExpect(jsonPath("$.reason").value("job_not_found"))

        fixture.mvc.perform(
            post("/api/jobs/${uuid(900)}/undo")
                .header(HttpHeaders.ORIGIN, fixture.lifecycle.status()!!.backendAddress)
        ).andExpect(status().isNotFound)
            .andExpect(jsonPath("$.reason").value("job_not_found"))
    }

    private fun fixture(): Fixture {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobId = JobId(uuid(1))
        RecordJobInput(store, writes).execute(
            JobInput(ImageReference("image"), ConfirmedMaskReference("mask"), null),
            jobId
        )
        val lifecycle = lifecycle()
        val history = MeshVersionUndoRedo(store, store, writes)
        return Fixture(
            temp,
            store,
            jobId,
            lifecycle,
            writes,
            MockMvcBuilders.standaloneSetup(
                MeshVersionHistoryController(GetCurrentMeshVersion(store, store), history, lifecycle)
            ).build()
        )
    }

    private fun lifecycle(): DesktopAppLifecycle = DesktopAppLifecycle(OwnedWorkerStarter {
        object : OwnedWorker {
            override val port = 43218
            override fun stop() = dev.template.app.worker.WorkerStopResult.STOPPED
            override fun release() = Unit
        }
    }).also { it.start(43217) }

    private fun uuid(number: Int) =
        UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")

    private inner class Fixture(
        val temp: Path,
        val store: FileSystemJobStore,
        val jobId: JobId,
        val lifecycle: DesktopAppLifecycle,
        val writes: JobFileWriteCoordinator,
        val mvc: MockMvc
    ) {
        fun createVersion(number: Int, parent: ResultId?): ResultId {
            val executionId = ExecutionId(uuid(number + 100))
            val execution = StartJobExecution(store, store, writes) { executionId }
                .execute(jobId, ProcessingKind(if (parent == null) "generation" else "smoothing"), parent)
            val output = temp.resolve("result-$number.obj").also { Files.writeString(it, "mesh-$number") }
            return checkNotNull(
                FinalizeExecutionResult(
                    store,
                    RecordExecutionOutcome(store, writes) { ResultId(uuid(number + 200)) },
                    store,
                    FileSystemResultFiles(temp),
                    writes
                ).execute(execution.id, output).resultId
            )
        }
    }
}
