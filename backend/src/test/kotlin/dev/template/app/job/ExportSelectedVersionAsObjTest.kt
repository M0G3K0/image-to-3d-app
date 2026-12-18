package dev.template.app.job

import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FileSystemResultFiles
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.storage.JobFileWriteCoordinator
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.io.TempDir

class ExportSelectedVersionAsObjTest {
    @TempDir
    lateinit var temp: Path

    @Test
    fun `処理中と後続版の追加後も要求時の版IDから同じOBJを書き出す`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(1) }
            .execute(JobInput(ImageReference("image"), ConfirmedMaskReference("mask"), null))
        val first = createVersion(store, writes, job.id, 1, 1, null, triangle("0"))
        SelectCurrentVersion(store).execute(job.id, first.id)
        val export = ExportSelectedVersionAsObj(store)

        // 処理が実行中でも、確定済みの選択版を指定して書き出せる。
        val pending = StartJobExecution(store, store, writes) { executionId(2) }
            .execute(job.id, ProcessingKind("smoothing"), inputVersionId = first.id)
        val duringProcessing = export.execute(job.id, first.id)
        assertTrue(duringProcessing!!.fileName.endsWith(".obj"))
        assertTrue(duringProcessing.contents.decodeToString().contains("v 0 0 0\n"))
        assertTrue(duringProcessing.contents.decodeToString().contains("vn 0.0 0.0 1.0\n"))
        RecordExecutionOutcome(store, writes).fail(pending.id)

        // 後続処理の完了で現在位置が移っても、要求済みの版IDは変わらない。
        val child = createVersion(store, writes, job.id, 3, 3, first.id, triangle("10"))
        assertEquals(child.id, store.findCurrentVersionByJobId(job.id))
        val afterNewVersion = export.execute(job.id, first.id)
        assertContentEquals(duringProcessing.contents, afterNewVersion!!.contents)
        assertTrue(afterNewVersion.contents.decodeToString().contains("v 0 0 0\n"))
        assertTrue(!afterNewVersion.contents.decodeToString().contains("v 10 0 0\n"))
    }

    @Test
    fun `別ジョブや未登録版は書き出さない`() {
        val writes = JobFileWriteCoordinator(temp)
        val store = FileSystemJobStore(temp, writes)
        val job = RecordJobInput(store, writes) { jobId(10) }
            .execute(JobInput(ImageReference("image"), ConfirmedMaskReference("mask"), null))

        assertNull(ExportSelectedVersionAsObj(store).execute(job.id, ResultId(uuid(999))))
        assertNull(ExportSelectedVersionAsObj(store).execute(jobId(20), ResultId(uuid(999))))
    }

    private fun createVersion(
        store: FileSystemJobStore,
        writes: JobFileWriteCoordinator,
        jobId: JobId,
        executionNumber: Int,
        resultNumber: Int,
        inputVersionId: ResultId?,
        mesh: String
    ): AvailableResult {
        val execution = StartJobExecution(store, store, writes) { executionId(executionNumber) }
            .execute(jobId, ProcessingKind("generation"), inputVersionId)
        val source = temp.resolve("source-$resultNumber.obj").also { Files.writeString(it, mesh) }
        FinalizeExecutionResult(
            store,
            RecordExecutionOutcome(store, writes) { ResultId(uuid(resultNumber)) },
            store,
            FileSystemResultFiles(temp),
            writes
        ).execute(execution.id, source, outputFormatIdentifier = "obj")
        return store.findAvailableResultsByJobId(jobId).single { it.id == ResultId(uuid(resultNumber)) }
    }

    private fun triangle(offset: String) = """
        mtllib mesh.mtl
        v $offset 0 0 1 0 0
        v 1 0 0
        v 0 1 0
        usemtl material
        f 1 2 3
    """.trimIndent()

    private fun jobId(number: Int) = JobId(uuid(number))
    private fun executionId(number: Int) = ExecutionId(uuid(number))
    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
