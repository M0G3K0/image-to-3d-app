package dev.template.app.job

import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class JobExecutionTest {
    @Test
    fun `実行IDごとに固定入力と状態を記録する`() {
        val jobs = InMemoryJobRepository()
        val executionRepository = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val start = StartJobExecution(jobs, executionRepository) {
            ExecutionId(UUID.fromString("00000000-0000-0000-0000-000000000101"))
        }

        val execution = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)

        assertEquals(ExecutionId(UUID.fromString("00000000-0000-0000-0000-000000000101")), execution.id)
        assertEquals(job.id, execution.jobId)
        assertEquals(job.input, execution.input)
        assertEquals(ExecutionStatus.RUNNING, execution.status)
        assertEquals(execution, executionRepository.findExecutionById(execution.id))
    }

    @Test
    fun `成功した実行の確定出力を利用可能な結果として登録する`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)
        val outcomes = RecordExecutionOutcome(executions) {
            ResultId(UUID.fromString("00000000-0000-0000-0000-000000000201"))
        }

        val succeeded = WorkerOutcomeStub(outcomes).succeed(execution.id, "output-ref-1")

        val result = assertNotNull(executions.findAvailableResultsByJobId(job.id).singleOrNull())
        assertEquals(ExecutionStatus.SUCCEEDED, succeeded.status)
        assertEquals(result.id, succeeded.resultId)
        assertEquals(execution.id, result.executionId)
        assertEquals(job.id, result.jobId)
        assertEquals(FinalizedOutputReference("output-ref-1"), result.output)
    }

    @Test
    fun `後続実行が失敗しても過去の成功結果を利用可能なまま保つ`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val first = startExecution(jobs, executions, job, 1)
        val outcomeIds = generateSequence(1) { it + 1 }.iterator()
        val outcomes = RecordExecutionOutcome(executions) {
            ResultId(UUID.fromString("00000000-0000-0000-0000-${outcomeIds.next().toString().padStart(12, '0')}"))
        }
        val worker = WorkerOutcomeStub(outcomes)
        worker.succeed(first.id, "first-output")

        val later = startExecution(jobs, executions, job, 2)
        val failed = worker.fail(later.id)

        assertEquals(ExecutionStatus.FAILED, failed.status)
        assertEquals(ExecutionStatus.SUCCEEDED, executions.findExecutionById(first.id)?.status)
        assertEquals(listOf(first.id), executions.findAvailableResultsByJobId(job.id).map { it.executionId })
    }

    @Test
    fun `停止確認済みの中止を失敗と区別し結果を作らない`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)
        RecordExecutionCancellationRequest(executions).execute(execution.id)

        val cancelled = WorkerOutcomeStub(RecordExecutionOutcome(executions)).confirmStoppedAfterCancellation(execution.id)

        assertEquals(ExecutionStatus.CANCELLED, cancelled.status)
        assertTrue(cancelled.status.isTerminal)
        assertNull(cancelled.resultId)
        assertTrue(executions.findAvailableResultsByJobId(job.id).isEmpty())
    }

    @Test
    fun `キャンセル要求だけでは中止にせず処理中状態を保つ`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)

        val requested = RecordExecutionCancellationRequest(executions).execute(execution.id)

        assertEquals(ExecutionStatus.RUNNING, requested.status)
        assertTrue(requested.cancellationRequested)
        assertEquals(requested, executions.findExecutionById(execution.id))
        assertTrue(executions.findAvailableResultsByJobId(job.id).isEmpty())
    }

    @Test
    fun `キャンセル要求のない停止を中止として確定できない`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)

        assertFailsWith<IllegalStateException> {
            RecordExecutionOutcome(executions).cancelAfterStopConfirmed(execution.id)
        }
        assertEquals(ExecutionStatus.RUNNING, executions.findExecutionById(execution.id)?.status)
    }

    @Test
    fun `確定済み入力と過去の成功結果はキャンセル中も保たれる`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val originalJob = jobs.saveInput()
        val previous = startExecution(jobs, executions, originalJob, 1)
        val outcomes = RecordExecutionOutcome(executions) {
            ResultId(UUID.fromString("00000000-0000-0000-0000-000000000301"))
        }
        outcomes.succeed(previous.id, FinalizedOutputReference("previous-success"))

        val editedJob = originalJob.copy(
            input = JobInputSnapshot(
                image = ImageReference("image-1"),
                confirmedMask = ConfirmedMaskReference("mask-v2"),
                annotation = "次の実行の注記"
            )
        )
        jobs.save(editedJob)
        val current = startExecution(jobs, executions, editedJob, 2)
        val fixedInput = current.input
        jobs.save(
            editedJob.copy(
                input = editedJob.input.copy(confirmedMask = ConfirmedMaskReference("mask-v3"))
            )
        )

        RecordExecutionCancellationRequest(executions).execute(current.id)
        val pending = assertNotNull(executions.findExecutionById(current.id))

        assertEquals(fixedInput, pending.input)
        assertEquals(ConfirmedMaskReference("mask-v2"), pending.input.confirmedMask)
        assertEquals(ExecutionStatus.RUNNING, pending.status)
        assertEquals(
            listOf(previous.id),
            executions.findAvailableResultsByJobId(originalJob.id).map { it.executionId }
        )
        assertEquals(ExecutionStatus.SUCCEEDED, executions.findExecutionById(previous.id)?.status)

        RecordExecutionOutcome(executions).cancelAfterStopConfirmed(current.id)

        assertEquals(fixedInput, executions.findExecutionById(current.id)?.input)
        assertEquals(
            listOf(previous.id),
            executions.findAvailableResultsByJobId(originalJob.id).map { it.executionId }
        )
    }

    @Test
    fun `成功と停止確認の競合は最初に確定した一つの結果だけを残す`() {
        listOf(true, false).forEachIndexed { index, stopWins ->
            val jobs = InMemoryJobRepository()
            val executions = InMemoryJobExecutionRepository()
            val job = jobs.saveInput()
            val execution = startExecution(jobs, executions, job, index + 1)
            RecordExecutionCancellationRequest(executions).execute(execution.id)
            val samePendingSnapshot = assertNotNull(executions.findExecutionById(execution.id))
            val cancelled = samePendingSnapshot.cancelAfterStopConfirmed()
            val result = AvailableResult(
                id = ResultId(
                    UUID.fromString("00000000-0000-0000-0000-${(401 + index).toString().padStart(12, '0')}")
                ),
                jobId = job.id,
                executionId = execution.id,
                output = FinalizedOutputReference("race-output-$index"),
                inputVersionId = samePendingSnapshot.inputVersionId,
                processingKind = samePendingSnapshot.processingKind,
                operationConditions = samePendingSnapshot.operationConditions
            )
            val succeeded = samePendingSnapshot.succeed(result)
            val winner = if (stopWins) cancelled else succeeded
            val loser = if (stopWins) succeeded else cancelled
            val winnerResult = if (stopWins) null else result

            executions.commitOutcome(samePendingSnapshot.status, winner, winnerResult)
            assertFailsWith<IllegalStateException> {
                executions.commitOutcome(
                    samePendingSnapshot.status,
                    loser,
                    if (stopWins) result else null
                )
            }

            assertEquals(winner.status, executions.findExecutionById(execution.id)?.status)
            assertEquals(
                if (stopWins) emptyList() else listOf(execution.id),
                executions.findAvailableResultsByJobId(job.id).map { it.executionId }
            )
        }
    }

    @Test
    fun `結果未確認は終端扱いせず後から失敗に確定できる`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)
        val outcomes = RecordExecutionOutcome(executions)

        val worker = WorkerOutcomeStub(outcomes)
        val unknown = worker.reportTemporarilyUnconfirmed(execution.id)
        val failed = worker.fail(execution.id)

        assertEquals(ExecutionStatus.OUTCOME_UNKNOWN, unknown.status)
        assertTrue(!unknown.status.isTerminal)
        assertNull(unknown.resultId)
        assertEquals(ExecutionStatus.FAILED, failed.status)
        assertTrue(executions.findAvailableResultsByJobId(job.id).isEmpty())
    }

    @Test
    fun `終端状態は別の終端状態で上書きできない`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)
        val outcomes = RecordExecutionOutcome(executions)
        outcomes.fail(execution.id)

        assertFailsWith<IllegalStateException> {
            outcomes.cancelAfterStopConfirmed(execution.id)
        }
        assertEquals(ExecutionStatus.FAILED, executions.findExecutionById(execution.id)?.status)
    }

    @Test
    fun `同じ開始状態から競合して確定した後続更新は上書きできない`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val job = jobs.saveInput()
        val execution = startExecution(jobs, executions, job)
        RecordExecutionCancellationRequest(executions).execute(execution.id)
        val cancellationPending = assertNotNull(executions.findExecutionById(execution.id))
        val failed = cancellationPending.fail()
        val cancelled = cancellationPending.cancelAfterStopConfirmed()

        executions.commitOutcome(cancellationPending.status, failed, result = null)

        assertFailsWith<IllegalStateException> {
            executions.commitOutcome(cancellationPending.status, cancelled, result = null)
        }
        assertEquals(ExecutionStatus.FAILED, executions.findExecutionById(execution.id)?.status)
    }

    @Test
    fun `存在しないジョブの実行は開始しない`() {
        val jobs = InMemoryJobRepository()
        val executions = InMemoryJobExecutionRepository()
        val start = StartJobExecution(jobs, executions)

        assertFailsWith<NoSuchElementException> {
            start.execute(
                JobId(UUID.fromString("00000000-0000-0000-0000-000000000999")),
                ProcessingKind("generation"),
                inputVersionId = null
            )
        }
        assertTrue(executions.savedExecutions.isEmpty())
    }

    private fun startExecution(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        job: JobRecord,
        id: Int = 1
    ): JobExecution = StartJobExecution(jobs, executions) {
        ExecutionId(UUID.fromString("00000000-0000-0000-0000-${id.toString().padStart(12, '0')}"))
    }.execute(job.id, ProcessingKind("generation"), inputVersionId = null)

    private class InMemoryJobRepository : JobRepository {
        private val jobs = mutableMapOf<JobId, JobRecord>()

        fun saveInput(): JobRecord {
            val job = JobRecord(
                id = JobId(UUID.fromString("00000000-0000-0000-0000-000000000001")),
                input = JobInputSnapshot(
                    image = ImageReference("image-1"),
                    confirmedMask = ConfirmedMaskReference("mask-v1"),
                    annotation = "開始時の注記"
                )
            )
            save(job)
            return job
        }

        override fun save(job: JobRecord) {
            jobs[job.id] = job
        }

        override fun findById(id: JobId): JobRecord? = jobs[id]
    }

    /** 実保存の代役。成功状態と結果は同じコミットで更新する。 */
    private class InMemoryJobExecutionRepository : JobExecutionRepository {
        val savedExecutions = linkedMapOf<ExecutionId, JobExecution>()
        private val results = mutableListOf<AvailableResult>()

        override fun saveStarted(execution: JobExecution) {
            require(execution.status == ExecutionStatus.RUNNING) { "開始記録は処理中でなければならない" }
            require(execution.id !in savedExecutions) { "実行IDが重複している" }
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
            check(current.status == expectedStatus && !current.status.isTerminal) {
                "実行状態が更新済みまたは終端済みのため変更できない"
            }
            require((execution.status == ExecutionStatus.SUCCEEDED) == (result != null)) {
                "成功状態と登録する結果の有無が一致しない"
            }
            if (result != null) {
                require(result.id == execution.resultId) { "実行の結果識別子と登録結果が一致しない" }
                require(result.executionId == execution.id && result.jobId == execution.jobId) {
                    "結果は更新対象の実行とジョブに属さなければならない"
                }
                require(
                    result.inputVersionId == execution.inputVersionId &&
                        result.processingKind == execution.processingKind &&
                        result.operationConditions == execution.operationConditions
                ) { "版の由来は当該実行の開始時に固定した値と一致しなければならない" }
            }
            require(result == null || result.id !in results.map { it.id }) { "結果IDが重複している" }
            savedExecutions[execution.id] = execution
            if (result != null) results += result
        }

        override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> =
            results.filter { it.jobId == jobId }
    }

    /** 実ワーカー接続の代役。停止・処理結果の確認後にバックエンドへ通知する。 */
    private class WorkerOutcomeStub(private val outcomes: RecordExecutionOutcome) {
        fun succeed(executionId: ExecutionId, outputReference: String) =
            outcomes.succeed(executionId, FinalizedOutputReference(outputReference))

        fun fail(executionId: ExecutionId) = outcomes.fail(executionId)

        fun confirmStoppedAfterCancellation(executionId: ExecutionId) =
            outcomes.cancelAfterStopConfirmed(executionId)

        fun reportTemporarilyUnconfirmed(executionId: ExecutionId) =
            outcomes.markOutcomeUnknown(executionId)
    }
}
