package dev.template.app.storage

import dev.template.app.job.AvailableResult
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.JobInputSnapshot
import dev.template.app.job.JobRecord
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ResultId
import dev.template.app.job.StartJobExecution
import java.io.IOException
import java.time.Clock
import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.nio.file.Files
import java.nio.file.Path
import java.util.Comparator
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class FileSystemJobStoreTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `ジョブ一覧は作成日時の降順で返し日時のない旧記録は末尾にする`() {
        val clock = MutableClock(Instant.parse("2026-01-01T00:00:00Z"))
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes, clock = clock)
        val olderId = jobId(50)
        val older = RecordJobInput(store, writes) { olderId }
            .execute(JobInput(ImageReference("image-old"), ConfirmedMaskReference("mask-old"), null))

        clock.current = Instant.parse("2026-01-02T00:00:00Z")
        val newerId = jobId(51)
        val newer = RecordJobInput(store, writes) { newerId }
            .execute(JobInput(ImageReference("image-new"), ConfirmedMaskReference("mask-new"), "新しいジョブ"))
        val newerCreatedAt = store.findAll().single { it.jobId == newerId }.createdAt
        store.save(newer)
        assertEquals(newerCreatedAt, store.findAll().single { it.jobId == newerId }.createdAt)

        val tiedId = jobId(52)
        RecordJobInput(store, writes) { tiedId }
            .execute(JobInput(ImageReference("image-tied"), ConfirmedMaskReference("mask-tied"), null))

        val legacyId = jobId(49)
        val legacyDirectory = temp.resolve("jobs/${legacyId.value}")
        Files.createDirectories(legacyDirectory)
        Files.writeString(
            legacyDirectory.resolve("job.json"),
            """{"schemaVersion":2,"jobId":"${legacyId.value}","input":{"imageReference":"image-legacy","confirmedMaskReference":"mask-legacy","annotation":null},"executions":[],"results":[]}"""
        )

        val unreadableId = jobId(53)
        val unreadableDirectory = temp.resolve("jobs/${unreadableId.value}")
        Files.createDirectories(unreadableDirectory)
        Files.writeString(unreadableDirectory.resolve("job.json"), "{broken")

        val expected = listOf(newer.id, tiedId, older.id, legacyId, unreadableId)
        val listed = store.findAll()
        assertEquals(expected, listed.map { it.jobId })
        assertEquals(listOf(legacyId, unreadableId), listed.takeLast(2).map { it.jobId })
        assertEquals(null, listed.last().createdAt)
        assertEquals(null, listed.last().job)
        val restartedStore = FileSystemJobStore(temp, writes, clock = clock)
        assertEquals(expected, restartedStore.findAll().map { it.jobId })
        assertEquals("2026-01-02T00:00:00Z", restartedStore.findAll().first().createdAt?.toString())
    }

    @Test
    fun `ジョブ・実行・確定結果をファイルに保存し新しいストアから読み戻す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val jobs = RecordJobInput(store, writes) { jobId(1) }
        val job = jobs.execute(JobInput(ImageReference("image-1"), ConfirmedMaskReference("mask-v1"), "注記"))
        val execution = StartJobExecution(store, store, writes) { executionId(1) }
            .execute(
                job.id,
                ProcessingKind("generation"),
                inputVersionId = null,
                operationConditions = mapOf("quality" to "standard")
            )
        val workOutput = temp.resolve("worker-output.mesh")
        Files.writeString(workOutput, "mesh bytes")
        val outcomes = RecordExecutionOutcome(store, writes) { ResultId(uuid(1)) }
        val finalized = FinalizeExecutionResult(store, outcomes, store, FileSystemResultFiles(temp), writes)

        val adapterConditions = mapOf(
            "model" to "TripoSR",
            "marchingCubesResolution" to "256",
            "vertexColor" to "true"
        )
        val completed = finalized.execute(
            execution.id,
            workOutput,
            outputFormatIdentifier = "obj",
            appliedConditions = adapterConditions
        )

        assertEquals(ExecutionStatus.SUCCEEDED, completed.status)
        val restartedStore = FileSystemJobStore(temp, writes)
        assertEquals(job, restartedStore.findById(job.id))
        val restoredExecution = assertNotNull(restartedStore.findExecutionById(execution.id))
        assertExecutionEquals(completed, restoredExecution)
        val restoredExecutions = restartedStore.findExecutionsByJobId(job.id)
        assertEquals(1, restoredExecutions.size)
        assertExecutionEquals(completed, restoredExecutions.single())
        val result = assertNotNull(restartedStore.findAvailableResultsByJobId(job.id).singleOrNull())
        assertEquals(completed.resultId, result.id)
        assertEquals(result.id, restartedStore.findCurrentVersionByJobId(job.id))
        assertEquals(execution.id, result.executionId)
        assertEquals("obj", result.outputFormatIdentifier)
        assertEquals(adapterConditions, result.appliedConditions)
        assertEquals(execution.input, restoredExecution.input)
        assertEquals(execution.inputVersionId, result.inputVersionId)
        assertEquals(mapOf("quality" to "standard"), result.operationConditions)
        assertTrue(result.output.value.matches(Regex("results/[0-9a-f-]{36}")))
        assertContentEquals(
            "mesh bytes".toByteArray(),
            Files.readAllBytes(restartedStore.resolveResultPath(job.id, result.output))
        )
        assertTrue(Files.isRegularFile(temp.resolve("jobs/${job.id.value}/job.json")))
        assertTrue(Files.readString(temp.resolve("jobs/${job.id.value}/job.json")).contains("\"schemaVersion\":3"))

        val changedForNextRun = job.copy(
            input = JobInputSnapshot(ImageReference("image-next"), ConfirmedMaskReference("mask-v2"), "次回の注記")
        )
        restartedStore.save(changedForNextRun)
        assertEquals(changedForNextRun, restartedStore.findById(job.id))
        assertEquals(job.input, restartedStore.findExecutionById(execution.id)?.input)
        assertEquals(listOf(result), restartedStore.findAvailableResultsByJobId(job.id))
    }

    @Test
    fun `結果ファイルが確定しない場合は成功記録を追加せず過去の成功を保持する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(2) }
            .execute(JobInput(ImageReference("image-2"), ConfirmedMaskReference("mask-v1"), null))
        val start = StartJobExecution(store, store, writes) { executionId(2) }
        val first = start.execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val goodOutput = temp.resolve("good.mesh").also { Files.writeString(it, "original mesh") }
        val outcomes = RecordExecutionOutcome(store, writes) { ResultId(uuid(2)) }
        val finalizer = FinalizeExecutionResult(store, outcomes, store, FileSystemResultFiles(temp), writes)
        finalizer.execute(first.id, goodOutput)
        val priorResult = store.findAvailableResultsByJobId(job.id).single()
        val priorBytes = Files.readAllBytes(store.resolveResultPath(job.id, priorResult.output))

        val second = StartJobExecution(store, store, writes) { executionId(3) }
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = null)
        assertFailsWith<IllegalArgumentException> {
            finalizer.execute(second.id, temp.resolve("missing-output.mesh"))
        }

        assertEquals(ExecutionStatus.RUNNING, store.findExecutionById(second.id)?.status)
        assertEquals(listOf(priorResult), store.findAvailableResultsByJobId(job.id))
        assertContentEquals(priorBytes, Files.readAllBytes(store.resolveResultPath(job.id, priorResult.output)))
    }

    @Test
    fun `版の親・処理条件と分岐を再起動後に読み戻し既存版を保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(20) }
            .execute(JobInput(ImageReference("image-20"), ConfirmedMaskReference("mask-v1"), "注記"))

        val root = saveVersion(
            store,
            writes,
            job,
            executionNumber = 20,
            resultNumber = 20,
            processingKind = "generation",
            inputVersionId = null,
            conditions = mapOf("model" to "model-a")
        )
        val leftBranch = saveVersion(
            store,
            writes,
            job,
            executionNumber = 21,
            resultNumber = 21,
            processingKind = "smoothing",
            inputVersionId = root.id,
            conditions = mapOf("strength" to "0.4")
        )
        val rightBranch = saveVersion(
            store,
            writes,
            job,
            executionNumber = 22,
            resultNumber = 22,
            processingKind = "alignment",
            inputVersionId = root.id,
            conditions = mapOf("axis" to "z", "mode" to "automatic")
        )
        val originalVersionBytes = listOf(root, leftBranch, rightBranch).associate { result ->
            result.id to Files.readAllBytes(store.resolveResultPath(job.id, result.output))
        }

        val restartedStore = FileSystemJobStore(temp, writes)
        val restoredVersions = restartedStore.findAvailableResultsByJobId(job.id)

        assertEquals(listOf(root, leftBranch, rightBranch), restoredVersions)
        assertEquals(null, restoredVersions[0].inputVersionId)
        assertEquals(root.id, restoredVersions[1].inputVersionId)
        assertEquals(root.id, restoredVersions[2].inputVersionId)
        assertEquals(ProcessingKind("smoothing"), restoredVersions[1].processingKind)
        assertEquals(mapOf("strength" to "0.4"), restoredVersions[1].operationConditions)
        assertEquals(ProcessingKind("alignment"), restoredVersions[2].processingKind)
        assertEquals(mapOf("axis" to "z", "mode" to "automatic"), restoredVersions[2].operationConditions)
        restoredVersions.forEach { result ->
            assertContentEquals(
                originalVersionBytes.getValue(result.id),
                Files.readAllBytes(restartedStore.resolveResultPath(job.id, result.output))
            )
        }

        val otherJob = RecordJobInput(restartedStore, writes) { jobId(23) }
            .execute(JobInput(ImageReference("image-23"), ConfirmedMaskReference("mask-v1"), null))
        val otherRoot = saveVersion(
            restartedStore,
            writes,
            otherJob,
            executionNumber = 23,
            resultNumber = 23,
            processingKind = "generation",
            inputVersionId = null,
            conditions = emptyMap()
        )
        val invalidExecutionId = executionId(24)

        assertFailsWith<IllegalArgumentException> {
            StartJobExecution(restartedStore, restartedStore, writes) { invalidExecutionId }
                .execute(job.id, ProcessingKind("smoothing"), inputVersionId = otherRoot.id)
        }
        assertEquals(null, restartedStore.findExecutionById(invalidExecutionId))
    }

    @Test
    fun `旧版job jsonを読み戻して親なしの既存結果を保ち次の書き込みで移行する`() {
        val jobId = jobId(25)
        val executionId = executionId(25)
        val resultId = ResultId(uuid(25))
        val jobDirectory = temp.resolve("jobs/${jobId.value}")
        val output = jobDirectory.resolve("results/${resultId.value}")
        Files.createDirectories(output.parent)
        Files.writeString(output, "legacy mesh")
        Files.writeString(
            jobDirectory.resolve("job.json"),
            """
                {
                  "schemaVersion": 1,
                  "jobId": "${jobId.value}",
                  "input": {"imageReference":"image-25","confirmedMaskReference":"mask-v1","annotation":null},
                  "executions": [{
                    "executionId":"${executionId.value}",
                    "jobId":"${jobId.value}",
                    "input":{"imageReference":"image-25","confirmedMaskReference":"mask-v1","annotation":null},
                    "processingKind":"generation",
                    "status":"SUCCEEDED",
                    "resultId":"${resultId.value}",
                    "cancellationRequested":false
                  }],
                  "results": [{
                    "resultId":"${resultId.value}",
                    "jobId":"${jobId.value}",
                    "executionId":"${executionId.value}",
                    "outputReference":"results/${resultId.value}"
                  }]
                }
            """.trimIndent()
        )
        val store = FileSystemJobStore(temp)

        val legacyResult = store.findAvailableResultsByJobId(jobId).single()

        assertEquals(resultId, legacyResult.id)
        assertEquals(null, legacyResult.inputVersionId)
        assertEquals(ProcessingKind("generation"), legacyResult.processingKind)
        assertEquals(emptyMap(), legacyResult.operationConditions)
        assertEquals(null, legacyResult.outputFormatIdentifier)
        assertEquals(emptyMap(), legacyResult.appliedConditions)
        assertContentEquals("legacy mesh".toByteArray(), Files.readAllBytes(output))

        val existingJob = assertNotNull(store.findById(jobId))
        store.save(existingJob)

        assertTrue(Files.readString(jobDirectory.resolve("job.json")).contains("\"schemaVersion\":3"))
        assertEquals(listOf(legacyResult), store.findAvailableResultsByJobId(jobId))
        assertContentEquals("legacy mesh".toByteArray(), Files.readAllBytes(output))
    }

    @Test
    fun `ジョブフォルダがシンボリックリンクなら管理ルート外へ結果を確定しない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(7) }
            .execute(JobInput(ImageReference("image-7"), ConfirmedMaskReference("mask-v1"), null))
        val execution = StartJobExecution(store, store, writes) { executionId(7) }
            .execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val jobDirectory = temp.resolve("jobs/${job.id.value}")
        val outsideDirectory = temp.resolve("outside-job-data")
        Files.move(jobDirectory, outsideDirectory)
        Files.createSymbolicLink(jobDirectory, outsideDirectory)
        val output = temp.resolve("outside-test-output.mesh").also { Files.writeString(it, "mesh") }
        val finalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(7)) },
            store,
            FileSystemResultFiles(temp),
            writes
        )

        assertFailsWith<IOException> { finalizer.execute(execution.id, output) }

        assertFalse(Files.exists(outsideDirectory.resolve("results")))
        assertTrue(Files.exists(outsideDirectory.resolve("job.json")))
    }

    @Test
    fun `同一ジョブの入力更新と結果確定は同時にメタデータを書き換えない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(8) }
            .execute(JobInput(ImageReference("image-before"), ConfirmedMaskReference("mask-before"), null))
        val execution = StartJobExecution(store, store, writes) { executionId(8) }
            .execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val output = temp.resolve("write-race-output.mesh").also { Files.writeString(it, "mesh") }
        val finalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(8)) },
            store,
            FileSystemResultFiles(temp),
            writes
        )
        val writeEntered = CountDownLatch(1)
        val releaseWrite = CountDownLatch(1)
        val writeFailure = AtomicReference<Throwable?>(null)
        val finalizationFailure = AtomicReference<Throwable?>(null)
        val finalizeFinished = CountDownLatch(1)
        val nextInput = JobInputSnapshot(ImageReference("image-after"), ConfirmedMaskReference("mask-after"), "later")

        val writerThread = thread {
            runCatching {
                writes.withJobWriteLock(job.id) {
                    store.save(job.copy(input = nextInput))
                    writeEntered.countDown()
                    check(releaseWrite.await(5, TimeUnit.SECONDS))
                }
            }.onFailure(writeFailure::set)
        }
        assertTrue(writeEntered.await(5, TimeUnit.SECONDS))
        val finalizeThread = thread {
            runCatching { finalizer.execute(execution.id, output) }
                .onFailure(finalizationFailure::set)
                .also { finalizeFinished.countDown() }
        }

        assertFalse(finalizeFinished.await(150, TimeUnit.MILLISECONDS))
        releaseWrite.countDown()
        assertTrue(finalizeFinished.await(5, TimeUnit.SECONDS))
        writerThread.join()
        finalizeThread.join()

        writeFailure.get()?.let { throw it }
        finalizationFailure.get()?.let { throw it }
        assertEquals(nextInput, store.findById(job.id)?.input)
        assertEquals(job.input, store.findExecutionById(execution.id)?.input)
        assertEquals(ExecutionStatus.SUCCEEDED, store.findExecutionById(execution.id)?.status)
    }

    @Test
    fun `メタデータ置換が失敗しても以前のジョブ記録を保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val workingStore = FileSystemJobStore(temp, writes)
        val original = RecordJobInput(workingStore, writes) { jobId(3) }
            .execute(JobInput(ImageReference("image-original"), ConfirmedMaskReference("mask-v1"), "original"))
        val metadata = temp.resolve("jobs/${original.id.value}/job.json")
        val originalBytes = Files.readAllBytes(metadata)
        val failingStore = FileSystemJobStore(temp, writes, atomicFileWriter = AtomicFileWriter { _, _ ->
            throw IOException("simulated disk full")
        })

        assertFailsWith<IOException> {
            failingStore.save(original.copy(input = JobInputSnapshot(ImageReference("image-new"), ConfirmedMaskReference("mask-v2"), "new")))
        }

        assertContentEquals(originalBytes, Files.readAllBytes(metadata))
        assertEquals(original, workingStore.findById(original.id))
    }

    @Test
    fun `結果ファイル確定後のメタデータ保存失敗では成功登録せず既存結果を保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(5) }
            .execute(JobInput(ImageReference("image-5"), ConfirmedMaskReference("mask-v1"), null))
        val firstExecution = StartJobExecution(store, store, writes) { executionId(5) }
            .execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val firstOutput = temp.resolve("first.mesh").also { Files.writeString(it, "prior result") }
        val finalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(5)) },
            store,
            FileSystemResultFiles(temp),
            writes
        )
        finalizer.execute(firstExecution.id, firstOutput)
        val existingResult = store.findAvailableResultsByJobId(job.id).single()
        val existingBytes = Files.readAllBytes(store.resolveResultPath(job.id, existingResult.output))

        val secondExecution = StartJobExecution(store, store, writes) { executionId(6) }
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = null)
        val failingStore = FileSystemJobStore(temp, writes, atomicFileWriter = AtomicFileWriter { _, _ ->
            throw IOException("simulated metadata save failure")
        })
        val failingFinalizer = FinalizeExecutionResult(
            failingStore,
            RecordExecutionOutcome(failingStore, writes) { ResultId(uuid(6)) },
            failingStore,
            FileSystemResultFiles(temp),
            writes
        )
        val secondOutput = temp.resolve("second.mesh").also { Files.writeString(it, "new result") }

        assertFailsWith<IOException> { failingFinalizer.execute(secondExecution.id, secondOutput) }

        assertEquals(ExecutionStatus.RUNNING, store.findExecutionById(secondExecution.id)?.status)
        assertEquals(listOf(existingResult), store.findAvailableResultsByJobId(job.id))
        assertContentEquals(existingBytes, Files.readAllBytes(store.resolveResultPath(job.id, existingResult.output)))
        val jobDirectory = temp.resolve("jobs/${job.id.value}")
        val files = Files.list(jobDirectory.resolve("results")).use { it.toList() }
        assertTrue(files.size >= 2, "失敗した結果ファイルは未登録のまま残り、成功結果として扱われない")
    }

    @Test
    fun `同一ジョブの削除区間と結果確定は重ならず確定は削除区間の後に行われる`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(4) }
            .execute(JobInput(ImageReference("image-4"), ConfirmedMaskReference("mask-v1"), null))
        val execution = StartJobExecution(store, store, writes) { executionId(4) }
            .execute(job.id, ProcessingKind("generation"), inputVersionId = null)
        val output = temp.resolve("output.mesh").also { Files.writeString(it, "mesh") }
        val finalizer = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(4)) },
            store,
            FileSystemResultFiles(temp),
            writes
        )
        val deleteEntered = CountDownLatch(1)
        val releaseDelete = CountDownLatch(1)
        val finalizeFinished = CountDownLatch(1)
        val finalizationFailure = AtomicReference<Throwable?>(null)
        val deletionFailure = AtomicReference<Throwable?>(null)
        val jobDirectory = temp.resolve("jobs/${job.id.value}")

        val simulatedDelete = thread {
            runCatching {
                writes.withJobWriteLock(job.id) {
                    deleteEntered.countDown()
                    check(releaseDelete.await(5, TimeUnit.SECONDS))
                    Files.walk(jobDirectory).use { paths ->
                        paths.sorted(Comparator.reverseOrder()).forEach(Files::delete)
                    }
                }
            }.onFailure(deletionFailure::set)
        }
        assertTrue(deleteEntered.await(5, TimeUnit.SECONDS))
        val finalizeThread = thread {
            runCatching { finalizer.execute(execution.id, output) }
                .onFailure(finalizationFailure::set)
                .also { finalizeFinished.countDown() }
        }

        assertFalse(finalizeFinished.await(150, TimeUnit.MILLISECONDS))
        releaseDelete.countDown()
        assertTrue(finalizeFinished.await(5, TimeUnit.SECONDS))
        simulatedDelete.join()
        finalizeThread.join()

        deletionFailure.get()?.let { throw it }
        assertTrue(finalizationFailure.get() is NoSuchElementException)
        assertFalse(Files.exists(jobDirectory))
        assertFalse(Files.exists(jobDirectory.resolve("results")))
    }

    private fun saveVersion(
        store: FileSystemJobStore,
        writes: JobFileWriteCoordinator,
        job: JobRecord,
        executionNumber: Int,
        resultNumber: Int,
        processingKind: String,
        inputVersionId: ResultId?,
        conditions: Map<String, String>
    ): AvailableResult {
        val suppliedConditions = conditions.toMutableMap()
        val execution = StartJobExecution(store, store, writes) { executionId(executionNumber) }
            .execute(
                job.id,
                ProcessingKind(processingKind),
                inputVersionId = inputVersionId,
                operationConditions = suppliedConditions
            )
        suppliedConditions["changed-after-start"] = "must-not-be-recorded"
        val output = temp.resolve("version-$resultNumber.mesh").also {
            Files.writeString(it, "mesh-$resultNumber")
        }
        FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(resultNumber)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(execution.id, output)
        return store.findAvailableResultsByJobId(job.id).single { it.id == ResultId(uuid(resultNumber)) }
    }

    private class MutableClock(var current: Instant) : Clock() {
        override fun getZone(): ZoneId = ZoneOffset.UTC
        override fun withZone(zone: ZoneId): Clock = this
        override fun instant(): Instant = current
    }

    private fun jobId(number: Int) = JobId(uuid(number))
    private fun executionId(number: Int) = dev.template.app.job.ExecutionId(uuid(number))
    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")

    private fun assertExecutionEquals(expected: dev.template.app.job.JobExecution, actual: dev.template.app.job.JobExecution) {
        assertEquals(expected.id, actual.id)
        assertEquals(expected.jobId, actual.jobId)
        assertEquals(expected.input, actual.input)
        assertEquals(expected.processingKind, actual.processingKind)
        assertEquals(expected.inputVersionId, actual.inputVersionId)
        assertEquals(expected.operationConditions, actual.operationConditions)
        assertEquals(expected.status, actual.status)
        assertEquals(expected.resultId, actual.resultId)
        assertEquals(expected.cancellationRequested, actual.cancellationRequested)
    }
}
