package dev.template.app.job

import dev.template.app.mesh.GeometryOnlyObjExporter
import java.nio.file.Path
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class ExportAndDeleteCoordinationTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `書き出しデータを作り終えるまでは削除処理が同じジョブロックへ入れない`() {
        val jobId = JobId(uuid(1))
        val job = JobRecord(jobId, JobInputSnapshot(ImageReference("image"), ConfirmedMaskReference("mask"), null))
        val exportEnteredReader = CountDownLatch(1)
        val allowExportToFinish = CountDownLatch(1)
        val deleteAttemptedLock = CountDownLatch(1)
        val deleteReadJob = CountDownLatch(1)
        val writes = ObservedCoordinator(temp, deleteAttemptedLock)
        val reader = FinalizedResultReader { _, _ ->
            exportEnteredReader.countDown()
            assertTrue(allowExportToFinish.await(5, TimeUnit.SECONDS))
            FinalizedResultFile("obj", "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n".toByteArray())
        }
        val exporter = ExportSelectedVersionAsObj(reader, GeometryOnlyObjExporter(), writes)
        val jobs = object : JobRepository {
            override fun save(job: JobRecord) = Unit
            override fun findById(id: JobId): JobRecord? {
                deleteReadJob.countDown()
                return job.takeIf { it.id == id }
            }
        }
        val executions = object : JobExecutionRepository {
            override fun saveStarted(execution: JobExecution) = Unit
            override fun findExecutionById(id: ExecutionId): JobExecution? = null
            override fun findExecutionsByJobId(jobId: JobId): List<JobExecution> = emptyList()
            override fun commitOutcome(expectedStatus: ExecutionStatus, execution: JobExecution, result: AvailableResult?) = Unit
            override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> = emptyList()
        }
        val deletion = DeleteJob(jobs, executions, JobDeletionRepository { true }, writes)
        val pool = Executors.newFixedThreadPool(2)
        try {
            val export = pool.submit<ObjExportFile?> {
                Thread.currentThread().name = "issue114-export"
                exporter.execute(jobId, ResultId(uuid(2)))
            }
            assertTrue(exportEnteredReader.await(5, TimeUnit.SECONDS))

            val delete = pool.submit<DeleteJobResult> {
                Thread.currentThread().name = "issue114-delete"
                deletion.execute(jobId)
            }
            assertTrue(deleteAttemptedLock.await(5, TimeUnit.SECONDS))
            assertTrue(
                !deleteReadJob.await(250, TimeUnit.MILLISECONDS),
                "書き出しデータの読み込み中に削除側がジョブを読み取った"
            )
            allowExportToFinish.countDown()

            assertNotNull(export.get(5, TimeUnit.SECONDS))
            assertEquals(DeleteJobResult.DELETED, delete.get(5, TimeUnit.SECONDS))
            assertTrue(deleteReadJob.await(5, TimeUnit.SECONDS))
        } finally {
            allowExportToFinish.countDown()
            pool.shutdownNow()
        }
    }

    private fun uuid(number: Int) =
        UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")

    private class ObservedCoordinator(
        root: Path,
        private val deleteAttempted: CountDownLatch
    ) : JobWriteCoordinator {
        private val delegate = dev.template.app.storage.JobFileWriteCoordinator(root)

        override fun <T> withJobWriteLock(jobId: JobId, action: () -> T): T = when (Thread.currentThread().name) {
            "issue114-export" -> delegate.withJobWriteLock(jobId, action)
            "issue114-delete" -> {
                deleteAttempted.countDown()
                delegate.withJobWriteLock(jobId, action)
            }
            else -> delegate.withJobWriteLock(jobId, action)
        }
    }
}
