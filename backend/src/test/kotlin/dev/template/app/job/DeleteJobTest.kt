package dev.template.app.job

import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class DeleteJobTest {
    @Test
    fun `ジョブがない場合は削除境界を呼ばない`() {
        var deleted = false
        val fixture = fixture(jobExists = false, executions = emptyList()) { deleted = true; true }

        assertEquals(DeleteJobResult.NOT_FOUND, fixture.delete.execute(fixture.job.id))
        assertFalse(deleted)
    }

    @Test
    fun `処理中・確認不能・追跡不能の実行があれば削除せず再試行可能な結果を返す`() {
        val running = execution(fixtureJob(), ExecutionStatus.RUNNING)
        val blockedExecutions = listOf(
            running,
            running.markCancellationRequested(),
            execution(fixtureJob(), ExecutionStatus.OUTCOME_UNKNOWN),
            execution(fixtureJob(), ExecutionStatus.UNTRACKABLE)
        )
        for (execution in blockedExecutions) {
            var deleted = false
            val fixture = fixture(executions = listOf(execution)) { deleted = true; true }

            assertEquals(DeleteJobResult.EXECUTION_NOT_CONFIRMED, fixture.delete.execute(fixture.job.id), execution.status.name)
            assertFalse(deleted, execution.status.name)
            assertTrue(fixture.jobs.findById(fixture.job.id) != null, execution.status.name)
        }
    }

    @Test
    fun `停止結果が終端状態になった後は明示的な再試行で削除する`() {
        var deleted = false
        val job = fixtureJob()
        val failed = execution(job, ExecutionStatus.FAILED)
        val fixture = fixture(job = job, executions = listOf(failed)) { deleted = true; true }

        assertEquals(DeleteJobResult.DELETED, fixture.delete.execute(job.id))
        assertTrue(deleted)
    }

    private fun fixture(
        jobExists: Boolean = true,
        job: JobRecord = fixtureJob(),
        executions: List<JobExecution>,
        delete: () -> Boolean
    ): Fixture {
        val jobs = TestJobs(job.takeIf { jobExists })
        val executionRepository = TestExecutions(executions)
        val deleteJob = DeleteJob(jobs, executionRepository, JobDeletionRepository { delete() })
        return Fixture(job, jobs, deleteJob)
    }

    private fun fixtureJob() = JobRecord(
        JobId(uuid(1)),
        JobInputSnapshot(ImageReference("image"), ConfirmedMaskReference("mask"), null)
    )

    private fun execution(job: JobRecord, status: ExecutionStatus): JobExecution {
        val started = JobExecution.start(ExecutionId(uuid(2)), job, ProcessingKind("generation"), null)
        return when (status) {
            ExecutionStatus.RUNNING -> started
            ExecutionStatus.OUTCOME_UNKNOWN -> started.markOutcomeUnknown()
            ExecutionStatus.UNTRACKABLE -> started.markUntrackable()
            ExecutionStatus.FAILED -> started.fail()
            else -> error("このテストの終端状態は $status ではない")
        }
    }

    private fun uuid(number: Int) =
        UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")

    private data class Fixture(val job: JobRecord, val jobs: TestJobs, val delete: DeleteJob)

    private class TestJobs(initial: JobRecord?) : JobRepository {
        private var job: JobRecord? = initial
        override fun save(job: JobRecord) { this.job = job }
        override fun findById(id: JobId): JobRecord? = job?.takeIf { it.id == id }
    }

    private class TestExecutions(private val items: List<JobExecution>) : JobExecutionRepository {
        override fun saveStarted(execution: JobExecution) = Unit
        override fun findExecutionById(id: ExecutionId): JobExecution? = items.singleOrNull { it.id == id }
        override fun findExecutionsByJobId(jobId: JobId): List<JobExecution> = items.filter { it.jobId == jobId }
        override fun commitOutcome(expectedStatus: ExecutionStatus, execution: JobExecution, result: AvailableResult?) = Unit
        override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> = emptyList()
    }
}
