package dev.template.app.storage

import dev.template.app.job.AvailableResult
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.FinalizedOutputReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobId
import dev.template.app.job.JobInputSnapshot
import dev.template.app.job.JobRecord
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.ProcessingKind
import dev.template.app.job.ResultId
import java.io.IOException
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.util.UUID
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

/** job.json一つをジョブ、実行、確定結果の管理記録として原子的に置き換えるファイル保存。 */
class FileSystemJobStore(
    root: Path,
    private val writes: JobWriteCoordinator = JobFileWriteCoordinator(root),
    private val mapper: ObjectMapper = jacksonObjectMapper(),
    private val atomicFileWriter: AtomicFileWriter = NioAtomicFileWriter()
) : JobRepository, JobExecutionRepository {
    private val root = root.toAbsolutePath().normalize()
    private val jobsDirectory = this.root.resolve("jobs")

    override fun save(job: JobRecord) = writes.withJobWriteLock(job.id) {
        val existing = readDocument(job.id)
        val document = existing?.copy(input = job.input.toPersisted()) ?: PersistedJobDocument(
            schemaVersion = SCHEMA_VERSION,
            jobId = job.id.value.toString(),
            input = job.input.toPersisted()
        )
        writeDocument(job.id, document)
    }

    override fun findById(id: JobId): JobRecord? = readDocument(id)?.toJobRecord()

    override fun saveStarted(execution: JobExecution) = writes.withJobWriteLock(execution.jobId) {
        require(execution.status == ExecutionStatus.RUNNING && !execution.cancellationRequested) {
            "開始時の実行記録は処理中でなければならない"
        }
        require(execution.resultId == null) { "開始時の実行に結果IDは付けられない" }
        val document = readDocument(execution.jobId)
            ?: throw IllegalStateException("ジョブがない実行は保存できない: ${execution.jobId}")
        require(document.input.toDomain() == execution.input) {
            "実行の入力は現在のジョブから固定したスナップショットと一致しなければならない"
        }
        check(document.executions.none { it.executionId == execution.id.value.toString() }) {
            "実行IDが重複している: ${execution.id}"
        }
        writeDocument(
            execution.jobId,
            document.copy(executions = document.executions + execution.toPersisted())
        )
    }

    override fun findExecutionById(id: ExecutionId): JobExecution? {
        if (!Files.isDirectory(jobsDirectory)) return null
        Files.list(jobsDirectory).use { directories ->
            val matches = directories
                .filter { Files.isDirectory(it) }
                .map { directory ->
                    val jobId = runCatching { JobId(UUID.fromString(directory.fileName.toString())) }.getOrNull()
                    jobId?.let { it to readDocument(it) }
                }
                .filter { pair -> pair?.second?.executions?.any { it.executionId == id.value.toString() } == true }
                .toList()
            check(matches.size <= 1) { "同じ実行IDが複数のジョブ記録にある: $id" }
            val document = matches.singleOrNull()?.second ?: return null
            return document.executions.single { it.executionId == id.value.toString() }.toDomain()
        }
    }

    override fun findExecutionsByJobId(jobId: JobId): List<JobExecution> =
        readDocument(jobId)?.executions?.map { it.toDomain() } ?: emptyList()

    override fun commitOutcome(
        expectedStatus: ExecutionStatus,
        execution: JobExecution,
        result: AvailableResult?
    ) = writes.withJobWriteLock(execution.jobId) {
        val document = readDocument(execution.jobId)
            ?: throw IllegalStateException("開始記録のない実行は更新できない: ${execution.id}")
        val index = document.executions.indexOfFirst { it.executionId == execution.id.value.toString() }
        check(index >= 0) { "開始記録のない実行は更新できない: ${execution.id}" }
        val current = document.executions[index].toDomain()
        check(current.status == expectedStatus && !current.status.isTerminal) {
            "実行状態が更新済みまたは終端済みのため変更できない: ${execution.id}"
        }
        require(execution.jobId == current.jobId && execution.input == current.input) {
            "更新で実行のジョブまたは固定入力を変更できない"
        }
        require((execution.status == ExecutionStatus.SUCCEEDED) == (result != null)) {
            "成功状態と登録する結果の有無が一致しない"
        }
        if (result != null) {
            require(result.id == execution.resultId && result.jobId == execution.jobId && result.executionId == execution.id) {
                "結果は更新対象の実行とジョブに属さなければならない"
            }
            check(document.results.none { it.resultId == result.id.value.toString() }) {
                "結果IDが重複している: ${result.id}"
            }
            val resultPath = resolveResultPath(execution.jobId, result.output)
            check(!Files.isSymbolicLink(resultPath) && Files.isRegularFile(resultPath, NOFOLLOW_LINKS)) {
                "確定済みの結果ファイルがないため登録できない: ${result.output.value}"
            }
        }
        val updatedExecutions = document.executions.toMutableList().also { it[index] = execution.toPersisted() }
        val updatedResults = if (result == null) document.results else document.results + result.toPersisted()
        writeDocument(execution.jobId, document.copy(executions = updatedExecutions, results = updatedResults))
    }

    override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> =
        readDocument(jobId)?.results?.map { it.toDomain() } ?: emptyList()

    /** 結果ファイルの保存先をジョブ管理ルート内に限定する。 */
    fun resolveResultPath(jobId: JobId, reference: FinalizedOutputReference): Path {
        val relative = Path.of(reference.value)
        require(!relative.isAbsolute && relative.nameCount == 2 && relative.getName(0).toString() == "results") {
            "結果参照はジョブ相対のresults配下でなければならない"
        }
        val jobDirectory = jobDirectory(jobId)
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        rejectSymbolicLink(jobDirectory, "ジョブフォルダ")
        rejectSymbolicLink(jobDirectory.resolve("results"), "結果フォルダ")
        val resolved = jobDirectory.resolve(relative).normalize()
        require(resolved.startsWith(jobDirectory.resolve("results"))) { "結果参照がジョブ管理領域外を指している" }
        return resolved
    }

    private fun readDocument(jobId: JobId): PersistedJobDocument? {
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        rejectSymbolicLink(jobDirectory(jobId), "ジョブフォルダ")
        val metadata = metadataPath(jobId)
        if (!Files.exists(metadata)) return null
        if (Files.isSymbolicLink(metadata) || !Files.isRegularFile(metadata)) {
            throw IOException("ジョブメタデータが通常の管理ファイルではない: $metadata")
        }
        val document = try {
            mapper.readValue(Files.readAllBytes(metadata), PersistedJobDocument::class.java)
        } catch (failure: Exception) {
            throw IOException("ジョブメタデータを読み取れない。自動修復せず元のファイルを保持する: $metadata", failure)
        }
        if (document.schemaVersion != SCHEMA_VERSION) {
            throw IOException("未対応のジョブメタデータ版 ${document.schemaVersion}: $metadata")
        }
        if (document.jobId != jobId.value.toString()) throw IOException("ジョブIDと保存先が一致しない: $metadata")
        if (document.executions.any { it.jobId != document.jobId }) throw IOException("別ジョブの実行記録が含まれる: $metadata")
        if (document.results.any { it.jobId != document.jobId }) throw IOException("別ジョブの結果が含まれる: $metadata")
        if (document.executions.map { it.executionId }.distinct().size != document.executions.size) {
            throw IOException("実行IDが重複している: $metadata")
        }
        if (document.results.map { it.resultId }.distinct().size != document.results.size) {
            throw IOException("結果IDが重複している: $metadata")
        }
        val executionsById = document.executions.associateBy { it.executionId }
        for (result in document.results) {
            val execution = executionsById[result.executionId]
                ?: throw IOException("結果に対応する実行記録がない: $metadata")
            if (execution.status != ExecutionStatus.SUCCEEDED.name || execution.resultId != result.resultId) {
                throw IOException("確定結果と実行状態が一致しない: $metadata")
            }
        }
        return document
    }

    private fun writeDocument(jobId: JobId, document: PersistedJobDocument) {
        val bytes = try {
            mapper.writeValueAsBytes(document)
        } catch (failure: Exception) {
            throw IOException("ジョブメタデータをJSONへ変換できない: $jobId", failure)
        }
        val directory = jobDirectory(jobId)
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        rejectSymbolicLink(directory, "ジョブフォルダ")
        atomicFileWriter.replace(metadataPath(jobId), bytes)
    }

    private fun rejectSymbolicLink(path: Path, label: String) {
        if (Files.isSymbolicLink(path)) throw IOException("${label}がシンボリックリンクのため処理を中止した: $path")
    }

    private fun jobDirectory(jobId: JobId) = jobsDirectory.resolve(jobId.value.toString())
    private fun metadataPath(jobId: JobId) = jobDirectory(jobId).resolve("job.json")

    private fun JobInputSnapshot.toPersisted() = PersistedInput(image.value, confirmedMask.value, annotation)
    private fun PersistedInput.toDomain() = JobInputSnapshot(ImageReference(imageReference), ConfirmedMaskReference(confirmedMaskReference), annotation)
    private fun JobRecord.toPersisted() = input.toPersisted()
    private fun PersistedJobDocument.toJobRecord() = JobRecord(JobId(UUID.fromString(jobId)), input.toDomain())

    private fun JobExecution.toPersisted() = PersistedExecution(
        executionId = id.value.toString(),
        jobId = jobId.value.toString(),
        input = input.toPersisted(),
        processingKind = processingKind.value,
        status = status.name,
        resultId = resultId?.value?.toString(),
        cancellationRequested = cancellationRequested
    )

    private fun PersistedExecution.toDomain() = JobExecution.restore(
        id = ExecutionId(UUID.fromString(executionId)),
        jobId = JobId(UUID.fromString(jobId)),
        input = input.toDomain(),
        processingKind = ProcessingKind(processingKind),
        status = ExecutionStatus.valueOf(status),
        resultId = resultId?.let { ResultId(UUID.fromString(it)) },
        cancellationRequested = cancellationRequested
    )

    private fun AvailableResult.toPersisted() = PersistedResult(
        resultId = id.value.toString(),
        jobId = jobId.value.toString(),
        executionId = executionId.value.toString(),
        outputReference = output.value
    )

    private fun PersistedResult.toDomain() = AvailableResult(
        id = ResultId(UUID.fromString(resultId)),
        jobId = JobId(UUID.fromString(jobId)),
        executionId = ExecutionId(UUID.fromString(executionId)),
        output = FinalizedOutputReference(outputReference)
    )

    private data class PersistedJobDocument(
        val schemaVersion: Int,
        val jobId: String,
        val input: PersistedInput,
        val executions: List<PersistedExecution> = emptyList(),
        val results: List<PersistedResult> = emptyList()
    )

    private data class PersistedInput(
        val imageReference: String,
        val confirmedMaskReference: String,
        val annotation: String?
    )

    private data class PersistedExecution(
        val executionId: String,
        val jobId: String,
        val input: PersistedInput,
        val processingKind: String,
        val status: String,
        val resultId: String?,
        val cancellationRequested: Boolean
    )

    private data class PersistedResult(
        val resultId: String,
        val jobId: String,
        val executionId: String,
        val outputReference: String
    )

    private companion object {
        const val SCHEMA_VERSION = 1
    }
}
