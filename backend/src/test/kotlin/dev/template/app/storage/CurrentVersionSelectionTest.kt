package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ResultId
import dev.template.app.job.StartJobExecution
import dev.template.app.job.SelectCurrentVersion
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.attribute.FileTime
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class CurrentVersionSelectionTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `履歴から任意の版を選び管理記録だけに保存して再起動後に戻す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 1)
        val root = createVersion(store, writes, job.id, executionNumber = 1, resultNumber = 1, inputVersionId = null)
        val child = createVersion(store, writes, job.id, executionNumber = 2, resultNumber = 2, inputVersionId = root.id)
        val jobMetadata = temp.resolve("jobs/${job.id.value}/job.json")
        val jobBytesBeforeSelection = Files.readAllBytes(jobMetadata)
        val resultBytes = store.findAvailableResultsByJobId(job.id).associate { result ->
            result.id to Files.readAllBytes(store.resolveResultPath(job.id, result.output))
        }

        SelectCurrentVersion(store).execute(job.id, root.id)

        val selectionFile = temp.resolve("jobs/${job.id.value}/current-version.json")
        assertEquals("{\"versionId\":\"${root.id.value}\"}", Files.readString(selectionFile))
        assertContentEquals(jobBytesBeforeSelection, Files.readAllBytes(jobMetadata))
        val restarted = FileSystemJobStore(temp, writes)
        assertEquals(root.id, restarted.findCurrentVersionByJobId(job.id))
        assertEquals(listOf(root, child), restarted.findAvailableResultsByJobId(job.id))
        restarted.findAvailableResultsByJobId(job.id).forEach { result ->
            assertContentEquals(resultBytes.getValue(result.id), Files.readAllBytes(restarted.resolveResultPath(job.id, result.output)))
        }
    }

    @Test
    fun `選択記録が欠落・破損・履歴外IDなら登録順の最新へ戻し記録を直さない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 3)
        val first = createVersion(store, writes, job.id, executionNumber = 3, resultNumber = 3, inputVersionId = null)
        val latest = createVersion(store, writes, job.id, executionNumber = 4, resultNumber = 4, inputVersionId = first.id)
        val selectionFile = temp.resolve("jobs/${job.id.value}/current-version.json")

        // 登録順が最新の結果を、ファイルの時刻が古くても最新として選ぶ。
        Files.setLastModifiedTime(store.resolveResultPath(job.id, latest.output), FileTime.fromMillis(1))
        Files.setLastModifiedTime(store.resolveResultPath(job.id, first.output), FileTime.fromMillis(2_000))
        Files.deleteIfExists(selectionFile)
        assertEquals(latest.id, store.findCurrentVersionByJobId(job.id))
        assertTrue(!Files.exists(selectionFile), "読み取りだけで選択記録を作らない")

        val corruptBytes = "not-json".toByteArray()
        Files.write(selectionFile, corruptBytes)
        assertEquals(latest.id, store.findCurrentVersionByJobId(job.id))
        assertContentEquals(corruptBytes, Files.readAllBytes(selectionFile))

        val missingVersionBytes = "{\"versionId\":\"${uuid(999)}\"}".toByteArray()
        Files.write(selectionFile, missingVersionBytes)
        assertEquals(latest.id, store.findCurrentVersionByJobId(job.id))
        assertContentEquals(missingVersionBytes, Files.readAllBytes(selectionFile))
    }

    @Test
    fun `版がないジョブは選択なしを返す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 5)
        val selectionFile = temp.resolve("jobs/${job.id.value}/current-version.json")

        assertNull(store.findCurrentVersionByJobId(job.id))
        Files.writeString(selectionFile, "broken")
        assertNull(store.findCurrentVersionByJobId(job.id))
        assertEquals("broken", Files.readString(selectionFile))
    }

    @Test
    fun `別ジョブの版と存在しない版を拒み現在位置を変えない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val firstJob = createJob(store, writes, 6)
        val secondJob = createJob(store, writes, 7)
        val first = createVersion(store, writes, firstJob.id, executionNumber = 6, resultNumber = 6, inputVersionId = null)
        val other = createVersion(store, writes, secondJob.id, executionNumber = 7, resultNumber = 7, inputVersionId = null)
        SelectCurrentVersion(store).execute(firstJob.id, first.id)

        assertFailsWith<IllegalArgumentException> {
            SelectCurrentVersion(store).execute(firstJob.id, other.id)
        }
        assertFailsWith<IllegalArgumentException> {
            SelectCurrentVersion(store).execute(firstJob.id, ResultId(uuid(998)))
        }
        assertEquals(first.id, store.findCurrentVersionByJobId(firstJob.id))
    }

    @Test
    fun `現在版の保存が失敗したら呼び出し側へ返し前回位置を保つ`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 8)
        val first = createVersion(store, writes, job.id, executionNumber = 8, resultNumber = 8, inputVersionId = null)
        val second = createVersion(store, writes, job.id, executionNumber = 9, resultNumber = 9, inputVersionId = first.id)
        SelectCurrentVersion(store).execute(job.id, first.id)
        val selectionFile = temp.resolve("jobs/${job.id.value}/current-version.json")
        val previousBytes = Files.readAllBytes(selectionFile)
        val normalWriter = NioAtomicFileWriter()
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicFileWriter = AtomicFileWriter { target, contents ->
                if (target.fileName.toString() == "current-version.json") throw IOException("simulated disk full")
                normalWriter.replace(target, contents)
            }
        )

        assertFailsWith<IOException> { SelectCurrentVersion(failingStore).execute(job.id, second.id) }

        assertContentEquals(previousBytes, Files.readAllBytes(selectionFile))
        assertEquals(first.id, store.findCurrentVersionByJobId(job.id))
    }

    @Test
    fun `結果完了時は入力版が現在位置なら新しい版を選び別の版を選択済みなら維持する`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 10)
        val root = createVersion(store, writes, job.id, executionNumber = 10, resultNumber = 10, inputVersionId = null)
        val branch = createVersion(store, writes, job.id, executionNumber = 11, resultNumber = 11, inputVersionId = root.id)
        assertEquals(branch.id, store.findCurrentVersionByJobId(job.id))

        SelectCurrentVersion(store).execute(job.id, root.id)
        val execution = StartJobExecution(store, store, writes) { executionId(12) }
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = root.id)
        val output = temp.resolve("completed-from-root.mesh").also { Files.writeString(it, "result-12") }
        val finalized = FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(12)) },
            store,
            FileSystemResultFiles(temp),
            writes
        )
        val completed = finalized.execute(execution.id, output)

        // The selected input was the root, so its successful child should replace it.
        assertEquals(completed.resultId, store.findCurrentVersionByJobId(job.id))

        val next = StartJobExecution(store, store, writes) { executionId(13) }
            .execute(job.id, ProcessingKind("alignment"), inputVersionId = root.id)
        SelectCurrentVersion(store).execute(job.id, branch.id)
        val nextOutput = temp.resolve("completed-after-navigation.mesh").also { Files.writeString(it, "result-13") }
        FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(13)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(next.id, nextOutput)

        assertEquals(branch.id, store.findCurrentVersionByJobId(job.id))
        assertEquals(4, store.findAvailableResultsByJobId(job.id).size)
    }

    @Test
    fun `完了時の現在位置保存に失敗したら成功結果を保ち前回位置と失敗内容を返す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = createJob(store, writes, 14)
        val root = createVersion(store, writes, job.id, executionNumber = 14, resultNumber = 14, inputVersionId = null)
        SelectCurrentVersion(store).execute(job.id, root.id)
        val execution = StartJobExecution(store, store, writes) { executionId(15) }
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = root.id)
        val output = temp.resolve("completed-before-selection-failure.mesh").also { Files.writeString(it, "result-15") }
        val normalWriter = NioAtomicFileWriter()
        val failingStore = FileSystemJobStore(
            temp,
            writes,
            atomicFileWriter = AtomicFileWriter { target, contents ->
                if (target.fileName.toString() == "current-version.json") throw IOException("simulated disk full")
                normalWriter.replace(target, contents)
            }
        )
        val finalizer = FinalizeExecutionResult(
            failingStore,
            RecordExecutionOutcome(failingStore, writes) { ResultId(uuid(15)) },
            failingStore,
            FileSystemResultFiles(temp),
            writes
        )

        val failure = assertFailsWith<CurrentVersionPersistenceException> {
            finalizer.execute(execution.id, output)
        }

        assertEquals(ExecutionStatus.SUCCEEDED, failure.completedExecution.status)
        assertEquals(ResultId(uuid(15)), failure.selectedVersionId)
        assertEquals(root.id, store.findCurrentVersionByJobId(job.id))
        assertEquals(2, store.findAvailableResultsByJobId(job.id).size)
    }

    private fun createJob(store: FileSystemJobStore, writes: JobFileWriteCoordinator, number: Int) =
        RecordJobInput(store, writes) { jobId(number) }
            .execute(JobInput(ImageReference("image-$number"), ConfirmedMaskReference("mask-v1"), null))

    private fun createVersion(
        store: FileSystemJobStore,
        writes: JobFileWriteCoordinator,
        jobId: JobId,
        executionNumber: Int,
        resultNumber: Int,
        inputVersionId: ResultId?
    ) = store.findAvailableResultsByJobId(jobId).let { existing ->
        val execution = StartJobExecution(store, store, writes) { executionId(executionNumber) }
            .execute(jobId, ProcessingKind("generation"), inputVersionId = inputVersionId)
        val output = temp.resolve("version-$resultNumber.mesh").also { Files.writeString(it, "mesh-$resultNumber") }
        FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(resultNumber)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(execution.id, output)
        store.findAvailableResultsByJobId(jobId).single { result -> existing.none { it.id == result.id } }
    }

    private fun jobId(number: Int) = JobId(uuid(number))
    private fun executionId(number: Int) = ExecutionId(uuid(number))
    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
