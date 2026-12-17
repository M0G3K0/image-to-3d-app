package dev.template.app.job

import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class GetJobDisplayStateTest {
    @Test
    fun `現在の処理とキャンセル要求を結果の有無から分けて返す`() {
        val fixture = Fixture()
        val job = fixture.createJob()
        val previous = fixture.start(job, "generation")
        fixture.outcomes.succeed(previous.id, FinalizedOutputReference("result-1"))
        val current = fixture.start(job, "alignment")
        assertEquals(false, fixture.query.execute(job.id).currentExecution?.cancellationRequested)
        fixture.cancellationRequests.execute(current.id)

        val state = fixture.query.execute(job.id)

        assertEquals(
            CurrentExecutionDisplay(
                executionId = current.id,
                processingName = "alignment",
                status = CurrentExecutionStatus.RUNNING,
                cancellationRequested = true
            ),
            state.currentExecution
        )
        assertTrue(state.hasAvailableResults)
        assertNull(state.latestExecutionProblem)
        assertEquals(ExecutionStatus.RUNNING, fixture.executions.findExecutionById(current.id)?.status)
    }

    @Test
    fun `過去の成功結果があっても後続の失敗を返す`() {
        val fixture = Fixture()
        val job = fixture.createJob()
        val previous = fixture.start(job, "generation")
        fixture.outcomes.succeed(previous.id, FinalizedOutputReference("result-1"))
        val failed = fixture.start(job, "smoothing")
        fixture.outcomes.fail(failed.id)

        val state = fixture.query.execute(job.id)

        assertNull(state.currentExecution)
        assertTrue(state.hasAvailableResults)
        assertEquals(
            LatestExecutionProblem(
                executionId = failed.id,
                processingName = "smoothing",
                outcome = LatestExecutionProblemKind.FAILED
            ),
            state.latestExecutionProblem
        )
        assertEquals(fixture.executions.findAvailableResultsByJobId(job.id).single().id, state.currentVersionId)
    }

    @Test
    fun `結果のない初回の失敗と中止も個別に返す`() {
        listOf(
            ExecutionStatus.FAILED to LatestExecutionProblemKind.FAILED,
            ExecutionStatus.CANCELLED to LatestExecutionProblemKind.CANCELLED
        ).forEachIndexed { index, (status, expectedProblem) ->
            val fixture = Fixture()
            val job = fixture.createJob()
            val execution = fixture.start(job, "generation-$index")
            if (status == ExecutionStatus.FAILED) {
                fixture.outcomes.fail(execution.id)
            } else {
                fixture.cancellationRequests.execute(execution.id)
                fixture.outcomes.cancelAfterStopConfirmed(execution.id)
            }

            val state = fixture.query.execute(job.id)

            assertNull(state.currentExecution)
            assertFalse(state.hasAvailableResults)
            assertEquals(
                LatestExecutionProblem(
                    executionId = execution.id,
                    processingName = "generation-$index",
                    outcome = expectedProblem
                ),
                state.latestExecutionProblem
            )
        }
    }

    @Test
    fun `中断を失敗や中止と区別した内部状態として返す`() {
        val fixture = Fixture()
        val job = fixture.createJob()
        val interrupted = fixture.start(job, "generation")
        val stopped = assertNotNull(fixture.executions.findExecutionById(interrupted.id))
            .interruptAfterStopConfirmed()
        fixture.executions.commitOutcome(interrupted.status, stopped, result = null)

        val state = fixture.query.execute(job.id)

        assertNull(state.currentExecution)
        assertFalse(state.hasAvailableResults)
        assertEquals(
            LatestExecutionProblem(
                executionId = interrupted.id,
                processingName = "generation",
                outcome = LatestExecutionProblemKind.INTERRUPTED
            ),
            state.latestExecutionProblem
        )
    }

    @Test
    fun `直近の終端問題は失敗・中止・中断から開始順で新しい実行を返す`() {
        val fixture = Fixture()
        val job = fixture.createJob()
        val failed = fixture.start(job, "generation")
        fixture.outcomes.fail(failed.id)
        val cancelled = fixture.start(job, "alignment")
        fixture.cancellationRequests.execute(cancelled.id)
        fixture.outcomes.cancelAfterStopConfirmed(cancelled.id)
        val interrupted = fixture.start(job, "smoothing")
        val stopped = assertNotNull(fixture.executions.findExecutionById(interrupted.id))
            .interruptAfterStopConfirmed()
        fixture.executions.commitOutcome(interrupted.status, stopped, result = null)

        val state = fixture.query.execute(job.id)

        assertEquals(
            LatestExecutionProblem(
                executionId = interrupted.id,
                processingName = "smoothing",
                outcome = LatestExecutionProblemKind.INTERRUPTED
            ),
            state.latestExecutionProblem
        )
    }

    @Test
    fun `実行がまだないジョブは三軸を空として返す`() {
        val fixture = Fixture()
        val job = fixture.createJob()

        assertEquals(JobDisplayState(null, false, null, null), fixture.query.execute(job.id))
    }

    @Test
    fun `存在しないジョブは照会できない`() {
        val fixture = Fixture()

        assertFailsWith<NoSuchElementException> {
            fixture.query.execute(JobId(UUID.fromString("00000000-0000-0000-0000-000000000999")))
        }
    }

    private class Fixture {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        private var nextExecution = 1
        private var nextResult = 1
        val outcomes = RecordExecutionOutcome(executions) {
            ResultId(idFor(nextResult++))
        }
        val cancellationRequests = RecordExecutionCancellationRequest(executions)
        val currentVersions = InMemoryCurrentVersionRepository(executions)
        val query = GetJobDisplayState(jobs, executions, currentVersions)

        fun createJob() = JobRecord(
            id = JobId(UUID.fromString("00000000-0000-0000-0000-000000000001")),
            input = JobInputSnapshot(
                image = ImageReference("image-1"),
                confirmedMask = ConfirmedMaskReference("mask-v1"),
                annotation = null
            )
        ).also(jobs::save)

        fun start(job: JobRecord, processingName: String) = StartJobExecution(jobs, executions) {
            ExecutionId(idFor(nextExecution++))
        }.execute(job.id, ProcessingKind(processingName), inputVersionId = null)

        private fun idFor(number: Int) =
            UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
    }

    private class InMemoryJobRepository : JobRepository {
        private val records = mutableMapOf<JobId, JobRecord>()

        override fun save(job: JobRecord) {
            records[job.id] = job
        }

        override fun findById(id: JobId): JobRecord? = records[id]
    }

    private class InMemoryCurrentVersionRepository(private val executions: JobExecutionRepository) : CurrentVersionRepository {
        private val selected = mutableMapOf<JobId, ResultId>()

        override fun findCurrentVersionByJobId(jobId: JobId): ResultId? =
            selected[jobId] ?: executions.findAvailableResultsByJobId(jobId).lastOrNull()?.id

        override fun selectCurrentVersion(jobId: JobId, versionId: ResultId) {
            require(executions.findAvailableResultsByJobId(jobId).any { it.id == versionId })
            selected[jobId] = versionId
        }
    }

    /** 実保存の代役。実行一覧は開始順を保つ。 */
    private class InMemoryJobExecutionRepository : JobExecutionRepository {
        private val savedExecutions = linkedMapOf<ExecutionId, JobExecution>()
        private val results = mutableListOf<AvailableResult>()

        override fun saveStarted(execution: JobExecution) {
            require(execution.status == ExecutionStatus.RUNNING)
            require(execution.id !in savedExecutions)
            savedExecutions[execution.id] = execution
        }

        override fun findExecutionById(id: ExecutionId): JobExecution? = savedExecutions[id]

        override fun findExecutionsByJobId(jobId: JobId): List<JobExecution> =
            savedExecutions.values.filter { it.jobId == jobId }

        override fun commitOutcome(
            expectedStatus: ExecutionStatus,
            execution: JobExecution,
            result: AvailableResult?
        ) {
            val current = savedExecutions[execution.id]
                ?: throw IllegalStateException("開始記録のない実行は更新できない")
            check(current.status == expectedStatus && !current.status.isTerminal)
            require((execution.status == ExecutionStatus.SUCCEEDED) == (result != null))
            if (result != null) {
                require(result.id == execution.resultId)
                require(result.executionId == execution.id && result.jobId == execution.jobId)
                require(results.none { it.id == result.id })
            }
            savedExecutions[execution.id] = execution
            if (result != null) results += result
        }

        override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> =
            results.filter { it.jobId == jobId }
    }
}
