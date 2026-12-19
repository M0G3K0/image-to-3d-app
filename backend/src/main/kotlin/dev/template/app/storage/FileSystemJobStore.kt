package dev.template.app.storage

import dev.template.app.job.AvailableResult
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.CurrentVersionRepository
import dev.template.app.job.DraftMaskStateRepository
import dev.template.app.job.DraftMaskStateRestoreResult
import dev.template.app.job.DraftId
import dev.template.app.job.DiscardUnstartedJob
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionFailureReason
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.FinalizedOutputReference
import dev.template.app.job.FinalizedResultReader
import dev.template.app.job.FinalizedResultFile
import dev.template.app.job.ImageReference
import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobDeletionRepository
import dev.template.app.job.JobId
import dev.template.app.job.JobInputSnapshot
import dev.template.app.job.JobListEntry
import dev.template.app.job.JobListRepository
import dev.template.app.job.JobRecord
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.ProcessingKind
import dev.template.app.job.ResultId
import dev.template.app.job.StartupSavedStateRepository
import dev.template.app.job.StartupSavedStateSnapshot
import dev.template.app.job.StartupStorageFinding
import dev.template.app.job.StartupStoredJob
import java.io.IOException
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.NoSuchFileException
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes
import java.time.Clock
import java.time.Instant
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.util.UUID
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

/** job.json一つをジョブ、実行、確定結果の管理記録として原子的に置き換えるファイル保存。 */
class FileSystemJobStore(
    root: Path,
    private val writes: JobWriteCoordinator = JobFileWriteCoordinator(root),
    private val mapper: ObjectMapper = jacksonObjectMapper(),
    private val atomicFileWriter: AtomicFileWriter = NioAtomicFileWriter(),
    private val atomicDirectoryRegistrar: AtomicDirectoryRegistrar = NioAtomicDirectoryRegistrar(),
    private val draftWrites: DraftWriteCoordinator = DraftFileWriteCoordinator(root),
    private val clock: Clock = Clock.systemUTC()
) : JobRepository, JobListRepository, JobExecutionRepository, CurrentVersionRepository, DraftMaskStateRepository,
    StartupSavedStateRepository, FinalizedResultReader, DiscardUnstartedJob, JobDeletionRepository {
    private val root = root.toAbsolutePath().normalize()
    private val jobsDirectory = this.root.resolve("jobs")
    private val draftsDirectory = this.root.resolve(DRAFTS_DIRECTORY)

    override fun save(job: JobRecord) = writes.withJobWriteLock(job.id) {
        val existing = readDocument(job.id)
        val document = existing?.copy(input = job.input.toPersisted()) ?: PersistedJobDocument(
            schemaVersion = SCHEMA_VERSION,
            jobId = job.id.value.toString(),
            input = job.input.toPersisted(),
            createdAt = clock.instant().toString()
        )
        writeDocument(job.id, document)
    }

    override fun findById(id: JobId): JobRecord? = readDocument(id)?.toJobRecord()

    /**
     * 登録済みjob.jsonだけを一覧に含める。壊れた記録は一覧から黙って落とさず読取失敗にする。
     * タイムスタンプのない旧記録は日時を捏造せず、最後にジョブID順で並べる。
     */
    override fun findAll(): List<JobListEntry> {
        rejectSymbolicLink(root, "管理ルート")
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        if (!Files.exists(jobsDirectory, NOFOLLOW_LINKS)) return emptyList()
        if (!Files.isDirectory(jobsDirectory, NOFOLLOW_LINKS)) {
            throw IOException("ジョブ管理フォルダが通常のフォルダではない: $jobsDirectory")
        }

        val entries = mutableListOf<JobListEntry>()
        Files.newDirectoryStream(jobsDirectory).use { directories ->
            for (directory in directories) {
                if (Files.isSymbolicLink(directory)) {
                    throw IOException("ジョブフォルダがシンボリックリンクのため一覧を中止した: $directory")
                }
                if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) {
                    throw IOException("ジョブ一覧に通常のフォルダではない項目がある: $directory")
                }
                val rawId = directory.fileName.toString()
                val jobId = try {
                    JobId(UUID.fromString(rawId))
                } catch (failure: IllegalArgumentException) {
                    throw IOException("ジョブ一覧に不正なジョブIDがある: $directory", failure)
                }
                if (jobId.value.toString() != rawId) {
                    throw IOException("ジョブ一覧のジョブID表記が正規形ではない: $directory")
                }
                val entry = try {
                    val document = readDocument(jobId) ?: continue
                    JobListEntry(jobId, document.toJobRecord(), document.createdAt?.let { Instant.parse(it) })
                } catch (_: Exception) {
                    // 壊れた記録を一覧から消さず、利用者が読み取れない状態を確認できるようにする。
                    JobListEntry(jobId, job = null, createdAt = null)
                }
                entries += entry
            }
        }

        return entries.sortedWith { left, right ->
            val timestampOrder = when {
                left.createdAt != null && right.createdAt != null -> right.createdAt.compareTo(left.createdAt)
                left.createdAt != null -> -1
                right.createdAt != null -> 1
                else -> 0
            }
            if (timestampOrder != 0) {
                timestampOrder
            } else {
                left.jobId.value.toString().compareTo(right.jobId.value.toString())
            }
        }
    }

    /** 確定レシートや他ジョブには触れず、登録済みジョブの所有フォルダだけを物理削除する。 */
    override fun deleteJobData(jobId: JobId): Boolean = writes.withJobWriteLock(jobId) {
        rejectSymbolicLink(root, "管理ルート")
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        val directory = jobDirectory(jobId)
        rejectSymbolicLink(directory, "ジョブフォルダ")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) return@withJobWriteLock false
        if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) {
            throw IOException("ジョブフォルダが通常のフォルダではない: $directory")
        }
        // 未登録・破損した領域をジョブとして推測して消さない。
        if (readDocument(jobId) == null) return@withJobWriteLock false
        deleteTree(directory)
        true
    }

    /** 下書き確定の失敗補償として、実行・結果を持たない新規ジョブだけを取り除く。 */
    override fun execute(jobId: JobId) = writes.withJobWriteLock(jobId) {
        val directory = jobDirectory(jobId)
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        rejectSymbolicLink(directory, "ジョブフォルダ")
        val document = readDocument(jobId) ?: return@withJobWriteLock
        check(document.executions.isEmpty() && document.results.isEmpty()) {
            "実行または結果を持つジョブは確定失敗の補償削除対象にできない"
        }
        deleteTree(directory)
    }

    /** 読めるジョブ、読めないメタデータ、未登録ファイルを読み取り専用で列挙する。 */
    override fun readStartupSnapshot(): StartupSavedStateSnapshot {
        val jobsAttributes = try {
            readAttributesOrNull(jobsDirectory)
        } catch (_: Exception) {
            return StartupSavedStateSnapshot(
                emptyList(),
                listOf(StartupStorageFinding.UnreadableStorageRoot(relativeStoragePath(jobsDirectory)))
            )
        } ?: return StartupSavedStateSnapshot(emptyList(), emptyList())
        if (jobsAttributes.isSymbolicLink || !jobsAttributes.isDirectory) {
            return StartupSavedStateSnapshot(
                emptyList(),
                listOf(StartupStorageFinding.UnreadableStorageRoot(relativeStoragePath(jobsDirectory)))
            )
        }

        val readableJobs = mutableListOf<StartupStoredJob>()
        val findings = mutableListOf<StartupStorageFinding>()
        val entries = try {
            Files.newDirectoryStream(jobsDirectory).use { it.toList() }
        } catch (_: Exception) {
            return StartupSavedStateSnapshot(
                emptyList(),
                listOf(StartupStorageFinding.UnreadableStorageRoot(relativeStoragePath(jobsDirectory)))
            )
        }

        for (entry in entries) {
            if (Files.isSymbolicLink(entry) || !Files.isDirectory(entry, NOFOLLOW_LINKS)) {
                collectUnregistered(entry, findings)
                continue
            }

            val jobId = runCatching { JobId(UUID.fromString(entry.fileName.toString())) }.getOrNull()
            if (jobId == null) {
                collectUnregistered(entry, findings)
                continue
            }

            val metadata = metadataPath(jobId)
            if (Files.isSymbolicLink(metadata) || !Files.isRegularFile(metadata, NOFOLLOW_LINKS)) {
                findings += StartupStorageFinding.UnreadableJob(relativeStoragePath(entry))
                continue
            }

            val document = try {
                readDocument(jobId)
            } catch (_: Exception) {
                null
            }
            if (document == null) {
                findings += StartupStorageFinding.UnreadableJob(relativeStoragePath(entry))
                continue
            }

            val domainExecutions = try {
                document.executions.map { it.toDomain() }.also {
                    document.results.forEach { result -> resolveResultPath(jobId, FinalizedOutputReference(result.outputReference)) }
                }
            } catch (_: Exception) {
                findings += StartupStorageFinding.UnreadableJob(relativeStoragePath(entry))
                continue
            }
            readableJobs += StartupStoredJob(jobId, domainExecutions)
            collectUnregisteredJobFiles(jobId, document, findings)
        }

        return StartupSavedStateSnapshot(readableJobs, findings)
    }

    /** 下書きと確定マスクとは別に、形式不透明な未確定マスク状態を保存する。 */
    override fun saveDraftMaskState(draftId: DraftId, bytes: ByteArray) {
        require(bytes.isNotEmpty()) { "未確定マスクの保存状態を空にできない" }
        val snapshot = bytes.copyOf()

        draftWrites.withDraftWriteLock(draftId) {
            if (!hasDraftRecord(draftId)) throw NoSuchElementException("下書きが見つからない: $draftId")

            val directory = draftMaskStateDirectory(draftId)
            rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
            rejectSymbolicLink(draftDirectory(draftId), "下書きフォルダ")
            rejectSymbolicLink(directory, "未確定マスクフォルダ")
            if (Files.exists(directory, NOFOLLOW_LINKS) && !Files.isDirectory(directory, NOFOLLOW_LINKS)) {
                throw IOException("未確定マスクの保存先が通常のフォルダではない: $directory")
            }
            Files.createDirectories(directory)
            rejectSymbolicLink(directory, "未確定マスクフォルダ")

            val stateFile = draftMaskStatePath(draftId)
            rejectSymbolicLink(stateFile, "未確定マスク状態")
            if (Files.exists(stateFile, NOFOLLOW_LINKS) && !Files.isRegularFile(stateFile, NOFOLLOW_LINKS)) {
                throw IOException("未確定マスク状態が通常ファイルではない: $stateFile")
            }
            atomicFileWriter.replace(stateFile, snapshot)
        }
    }

    /** バイト列を解釈・修復せずに読み戻す。 */
    override fun restoreDraftMaskState(draftId: DraftId): DraftMaskStateRestoreResult = draftWrites.withDraftWriteLock(draftId) {
        if (!hasDraftRecord(draftId)) throw NoSuchElementException("下書きが見つからない: $draftId")

        try {
            val directory = draftMaskStateDirectory(draftId)
            rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
            rejectSymbolicLink(draftDirectory(draftId), "下書きフォルダ")
            rejectSymbolicLink(directory, "未確定マスクフォルダ")
            val directoryAttributes = readAttributesOrNull(directory)
                ?: return@withDraftWriteLock DraftMaskStateRestoreResult.NoSavedState
            if (!directoryAttributes.isDirectory) return@withDraftWriteLock DraftMaskStateRestoreResult.Unrestorable

            val stateFile = draftMaskStatePath(draftId)
            rejectSymbolicLink(stateFile, "未確定マスク状態")
            val stateAttributes = readAttributesOrNull(stateFile)
                ?: return@withDraftWriteLock DraftMaskStateRestoreResult.NoSavedState
            if (!stateAttributes.isRegularFile) return@withDraftWriteLock DraftMaskStateRestoreResult.Unrestorable

            val bytes = Files.readAllBytes(stateFile)
            if (bytes.isEmpty()) return@withDraftWriteLock DraftMaskStateRestoreResult.Unrestorable
            DraftMaskStateRestoreResult.Restored(bytes)
        } catch (_: IOException) {
            // 保存データと確定マスクは変更せず、呼び出し側が読み取り不能として扱う。
            DraftMaskStateRestoreResult.Unrestorable
        } catch (_: SecurityException) {
            DraftMaskStateRestoreResult.Unrestorable
        }
    }

    /** PNGと変換条件JSONを同じジョブに登録し、両方がそろった組だけを公開する。 */
    fun registerGeneratedInput(
        jobId: JobId,
        png: ByteArray,
        conditions: GeneratedInputConditions
    ): GeneratedInputId {
        require(isPng(png)) { "生成用画像はPNGでなければならない" }

        return writes.withJobWriteLock(jobId) {
            if (readDocument(jobId) == null) throw NoSuchElementException("所有ジョブが見つからない: $jobId")

            val generatedInputsDirectory = generatedInputsDirectory(jobId)
            rejectSymbolicLink(generatedInputsDirectory, "派生入力フォルダ")
            if (Files.exists(generatedInputsDirectory, NOFOLLOW_LINKS) && !Files.isDirectory(generatedInputsDirectory, NOFOLLOW_LINKS)) {
                throw IOException("派生入力の保存先が通常のフォルダではない: $generatedInputsDirectory")
            }
            Files.createDirectories(generatedInputsDirectory)
            rejectSymbolicLink(generatedInputsDirectory, "派生入力フォルダ")

            val id = GeneratedInputId(UUID.randomUUID())
            val stagingDirectory = Files.createTempDirectory(generatedInputsDirectory, ".pending-")
            try {
                atomicFileWriter.replace(stagingDirectory.resolve(IMAGE_FILE_NAME), png)
                val record = conditions.toPersisted(id, jobId)
                val recordBytes = try {
                    mapper.writeValueAsBytes(record)
                } catch (failure: Exception) {
                    throw IOException("生成用画像の変換条件をJSONへ変換できない: $jobId/$id", failure)
                }
                atomicFileWriter.replace(stagingDirectory.resolve(RECORD_FILE_NAME), recordBytes)
                atomicDirectoryRegistrar.register(
                    stagingDirectory,
                    generatedInputsDirectory.resolve(id.value.toString())
                )
                id
            } catch (failure: Throwable) {
                try {
                    deleteTree(stagingDirectory)
                } catch (cleanupFailure: Throwable) {
                    failure.addSuppressed(cleanupFailure)
                }
                throw failure
            }
        }
    }

    /** 指定した所有ジョブ内の派生入力を読み戻す。別ジョブの記録は検索しない。 */
    fun findGeneratedInput(jobId: JobId, id: GeneratedInputId): StoredGeneratedInput? {
        if (readDocument(jobId) == null) return null

        val generatedInputsDirectory = generatedInputsDirectory(jobId)
        rejectSymbolicLink(generatedInputsDirectory, "派生入力フォルダ")
        if (!Files.exists(generatedInputsDirectory, NOFOLLOW_LINKS)) return null
        if (!Files.isDirectory(generatedInputsDirectory, NOFOLLOW_LINKS)) {
            throw IOException("派生入力の保存先が通常のフォルダではない: $generatedInputsDirectory")
        }

        val entryDirectory = generatedInputsDirectory.resolve(id.value.toString())
        rejectSymbolicLink(entryDirectory, "派生入力記録フォルダ")
        if (!Files.exists(entryDirectory, NOFOLLOW_LINKS)) return null
        if (!Files.isDirectory(entryDirectory, NOFOLLOW_LINKS)) {
            throw IOException("派生入力記録が通常のフォルダではない: $entryDirectory")
        }

        val recordPath = entryDirectory.resolve(RECORD_FILE_NAME)
        rejectSymbolicLink(recordPath, "派生入力記録")
        if (!Files.isRegularFile(recordPath, NOFOLLOW_LINKS)) {
            throw IOException("派生入力記録JSONがない、または通常ファイルではない: $recordPath")
        }
        val record = try {
            mapper.readValue(Files.readAllBytes(recordPath), PersistedGeneratedInputRecord::class.java)
        } catch (failure: Exception) {
            throw IOException("派生入力記録JSONを読み取れない。自動修復せず元のファイルを保持する: $recordPath", failure)
        }
        val expectedImageReference = "generated-inputs/${id.value}/$IMAGE_FILE_NAME"
        if (record.schemaVersion != GENERATED_INPUT_SCHEMA_VERSION) {
            throw IOException("未対応の派生入力記録版 ${record.schemaVersion}: $recordPath")
        }
        if (record.generatedInputId != id.value.toString() || record.jobId != jobId.value.toString()) {
            throw IOException("派生入力記録のIDまたは所有ジョブが保存先と一致しない: $recordPath")
        }
        if (record.generatedImageReference != expectedImageReference) {
            throw IOException("派生画像参照が記録フォルダ内を指していない: $recordPath")
        }

        val imagePath = entryDirectory.resolve(IMAGE_FILE_NAME)
        rejectSymbolicLink(imagePath, "派生画像")
        if (!Files.isRegularFile(imagePath, NOFOLLOW_LINKS)) {
            throw IOException("派生PNGがない、または通常ファイルではない: $imagePath")
        }
        val png = Files.readAllBytes(imagePath)
        if (!isPng(png)) throw IOException("派生画像のPNG署名が不正: $imagePath")

        return StoredGeneratedInput(id, jobId, png, record.toConditions())
    }

    /** 品質比較記録を所有ジョブの管理領域へ原子的に保存する。 */
    fun saveQualityComparison(jobId: JobId, comparisonId: String, contents: ByteArray): String =
        writes.withJobWriteLock(jobId) {
            if (readDocument(jobId) == null) throw NoSuchElementException("所有ジョブが見つからない: $jobId")
            validateQualityComparison(comparisonId, jobId, contents)
            val directory = qualityComparisonsDirectory(jobId)
            rejectSymbolicLink(directory, "品質比較記録フォルダ")
            if (Files.exists(directory, NOFOLLOW_LINKS) && !Files.isDirectory(directory, NOFOLLOW_LINKS)) {
                throw IOException("品質比較記録の保存先が通常のフォルダではない: $directory")
            }
            Files.createDirectories(directory)
            rejectSymbolicLink(directory, "品質比較記録フォルダ")
            val target = qualityComparisonPath(jobId, comparisonId)
            rejectSymbolicLink(target, "品質比較記録")
            if (Files.exists(target, NOFOLLOW_LINKS) && !Files.isRegularFile(target, NOFOLLOW_LINKS)) {
                throw IOException("品質比較記録が通常ファイルではない: $target")
            }
            atomicFileWriter.replace(target, contents)
            "$QUALITY_COMPARISONS_DIRECTORY/$comparisonId.json"
        }

    /** 品質比較記録は所有ジョブのIDとJSON内の識別子を照合して読み戻す。 */
    fun findQualityComparison(jobId: JobId, comparisonId: String): ByteArray? = writes.withJobWriteLock(jobId) {
        if (readDocument(jobId) == null) return@withJobWriteLock null
        val directory = qualityComparisonsDirectory(jobId)
        rejectSymbolicLink(directory, "品質比較記録フォルダ")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) return@withJobWriteLock null
        if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) throw IOException("品質比較記録フォルダが通常のフォルダではない: $directory")
        val target = qualityComparisonPath(jobId, comparisonId)
        rejectSymbolicLink(target, "品質比較記録")
        if (!Files.exists(target, NOFOLLOW_LINKS)) return@withJobWriteLock null
        if (!Files.isRegularFile(target, NOFOLLOW_LINKS)) throw IOException("品質比較記録が通常ファイルではない: $target")
        Files.readAllBytes(target).also { validateQualityComparison(comparisonId, jobId, it) }
    }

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
        execution.inputVersionId?.let { inputVersionId ->
            require(document.results.any { it.resultId == inputVersionId.value.toString() }) {
                "親版は同じジョブに保存済みでなければならない: $inputVersionId"
            }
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
        require(
            execution.jobId == current.jobId &&
                execution.input == current.input &&
                execution.processingKind == current.processingKind &&
                execution.inputVersionId == current.inputVersionId &&
                execution.operationConditions == current.operationConditions
        ) {
            "更新で実行のジョブ、固定入力、親版、処理、条件を変更できない"
        }
        require((execution.status == ExecutionStatus.SUCCEEDED) == (result != null)) {
            "成功状態と登録する結果の有無が一致しない"
        }
        if (result != null) {
            require(result.id == execution.resultId && result.jobId == execution.jobId && result.executionId == execution.id) {
                "結果は更新対象の実行とジョブに属さなければならない"
            }
            require(
                result.inputVersionId == execution.inputVersionId &&
                    result.processingKind == execution.processingKind &&
                    result.operationConditions == execution.operationConditions
            ) {
                "版の親、処理、条件は実行開始時に固定した値と一致しなければならない"
            }
            require(result.id != result.inputVersionId) { "版は自分自身を親にできない" }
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

    override fun findAvailableResultsByJobId(jobId: JobId): List<AvailableResult> {
        val document = readDocument(jobId) ?: return emptyList()
        val executions = document.executions.associateBy { it.executionId }
        return document.results.map { result ->
            val execution = executions.getValue(result.executionId)
            result.toDomain(execution)
        }
    }

    /** 登録済み版IDだけを読み、現在位置の変更や新しい版の追加に影響されないようにする。 */
    override fun readAvailableResult(jobId: JobId, resultId: ResultId): FinalizedResultFile? = writes.withJobWriteLock(jobId) {
        val document = readDocument(jobId) ?: return@withJobWriteLock null
        val result = document.results.firstOrNull { it.resultId == resultId.value.toString() }
            ?: return@withJobWriteLock null
        val path = resolveResultPath(jobId, FinalizedOutputReference(result.outputReference))
        rejectSymbolicLink(path, "確定済み結果")
        if (!Files.isRegularFile(path, NOFOLLOW_LINKS)) {
            throw IOException("登録済み結果ファイルが通常ファイルではない: $path")
        }
        FinalizedResultFile(result.outputFormatIdentifier, Files.readAllBytes(path))
    }

    /** 選択記録を復元できない場合は最新登録版へ戻し、ファイルは自動修復しない。 */
    override fun findCurrentVersionByJobId(jobId: JobId): ResultId? = writes.withJobWriteLock(jobId) {
        val document = readDocument(jobId) ?: return@withJobWriteLock null
        val latest = document.results.lastOrNull()?.resultId?.let { ResultId(UUID.fromString(it)) }
            ?: return@withJobWriteLock null
        val selectionFile = currentVersionPath(jobId)
        if (!Files.exists(selectionFile, NOFOLLOW_LINKS)) return@withJobWriteLock latest

        try {
            rejectSymbolicLink(selectionFile, "現在版の選択記録")
            if (!Files.isRegularFile(selectionFile, NOFOLLOW_LINKS)) {
                throw IOException("現在版の選択記録が通常ファイルではない: $selectionFile")
            }
            val selection = mapper.readValue(
                Files.readAllBytes(selectionFile),
                PersistedCurrentVersion::class.java
            )
            val selectedId = ResultId(UUID.fromString(selection.versionId))
            if (document.results.any { it.resultId == selectedId.value.toString() }) selectedId else latest
        } catch (_: Exception) {
            // 破損・読取不能・履歴にないIDは、最新登録版へフォールバックするだけで記録を書き換えない。
            latest
        }
    }

    /** 選択は版ファイルを変更せず、ジョブ管理領域の小さな記録だけを原子的に置き換える。 */
    override fun selectCurrentVersion(jobId: JobId, versionId: ResultId) = writes.withJobWriteLock(jobId) {
        val document = readDocument(jobId)
            ?: throw NoSuchElementException("所有ジョブが見つからない: $jobId")
        require(document.results.any { it.resultId == versionId.value.toString() }) {
            "選択する版は同じジョブに登録済みでなければならない: $versionId"
        }
        val selectionFile = currentVersionPath(jobId)
        rejectSymbolicLink(selectionFile, "現在版の選択記録")
        if (Files.exists(selectionFile, NOFOLLOW_LINKS) && !Files.isRegularFile(selectionFile, NOFOLLOW_LINKS)) {
            throw IOException("現在版の選択記録が通常ファイルではない: $selectionFile")
        }
        val bytes = try {
            mapper.writeValueAsBytes(PersistedCurrentVersion(versionId.value.toString()))
        } catch (failure: Exception) {
            throw IOException("現在版の選択記録をJSONへ変換できない: $jobId", failure)
        }
        atomicFileWriter.replace(selectionFile, bytes)
    }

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
        val storedDocument = try {
            mapper.readValue(Files.readAllBytes(metadata), PersistedJobDocument::class.java)
        } catch (failure: Exception) {
            throw IOException("ジョブメタデータを読み取れない。自動修復せず元のファイルを保持する: $metadata", failure)
        }
        val document = when (storedDocument.schemaVersion) {
            LEGACY_SCHEMA_VERSION, PREVIOUS_SCHEMA_VERSION -> storedDocument.copy(schemaVersion = SCHEMA_VERSION)
            SCHEMA_VERSION -> storedDocument
            else -> throw IOException("未対応のジョブメタデータ版 ${storedDocument.schemaVersion}: $metadata")
        }
        try {
            document.createdAt?.let { Instant.parse(it) }
        } catch (failure: Exception) {
            throw IOException("ジョブ作成日時を読み取れない: $metadata", failure)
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
        val resultIds = document.results.mapTo(mutableSetOf()) { it.resultId }
        for (execution in document.executions) {
            val inputVersionId = execution.inputVersionId
            if (inputVersionId != null && inputVersionId !in resultIds) {
                throw IOException("実行の親版が同じジョブの確定結果にない: $metadata")
            }
        }
        for (result in document.results) {
            val execution = executionsById[result.executionId]
                ?: throw IOException("結果に対応する実行記録がない: $metadata")
            if (execution.status != ExecutionStatus.SUCCEEDED.name || execution.resultId != result.resultId) {
                throw IOException("確定結果と実行状態が一致しない: $metadata")
            }
            if (execution.inputVersionId == result.resultId) {
                throw IOException("版が自分自身を親として参照している: $metadata")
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

    private fun readAttributesOrNull(path: Path): BasicFileAttributes? = try {
        Files.readAttributes(path, BasicFileAttributes::class.java, NOFOLLOW_LINKS)
    } catch (_: NoSuchFileException) {
        null
    }

    private fun generatedInputsDirectory(jobId: JobId) = jobDirectory(jobId).resolve(GENERATED_INPUTS_DIRECTORY)

    private fun qualityComparisonsDirectory(jobId: JobId) = jobDirectory(jobId).resolve(QUALITY_COMPARISONS_DIRECTORY)

    private fun qualityComparisonPath(jobId: JobId, comparisonId: String): Path {
        require(COMPARISON_ID.matches(comparisonId)) { "比較IDは安全なファイル名要素でなければならない" }
        return qualityComparisonsDirectory(jobId).resolve("$comparisonId.json")
    }

    private fun validateQualityComparison(comparisonId: String, jobId: JobId, contents: ByteArray) {
        require(COMPARISON_ID.matches(comparisonId)) { "比較IDは安全なファイル名要素でなければならない" }
        val node = try {
            mapper.readTree(contents)
        } catch (failure: Exception) {
            throw IOException("品質比較記録JSONを読み取れない", failure)
        }
        if (!node.isObject || node.path("schemaVersion").asInt(-1) != QUALITY_COMPARISON_SCHEMA_VERSION ||
            node.path("comparisonId").asString() != comparisonId || node.path("ownerJobId").asString() != jobId.value.toString() ||
            !node.path("recordedAt").isString || !node.path("evaluation").isObject ||
            !node.path("observedDeficiency").isObject || !node.path("baseline").isObject ||
            !node.path("trialFrame").isObject || !node.path("trials").isArray
        ) {
            throw IOException("品質比較記録の必須項目または所有情報が保存先と一致しない")
        }
        for (trial in node.path("trials")) {
            if (!trial.isObject || !trial.path("changedConditions").isArray ||
                trial.path("executionStatus").asString() !in QUALITY_COMPARISON_STATUSES ||
                !trial.path("measurements").isObject
            ) {
                throw IOException("品質比較記録の試行項目が不正である")
            }
        }
    }

    private fun draftDirectory(draftId: DraftId) = draftsDirectory.resolve(draftId.value.toString())
    private fun draftRecordPath(draftId: DraftId) = draftDirectory(draftId).resolve(DRAFT_RECORD_FILE_NAME)
    private fun hasDraftRecord(draftId: DraftId): Boolean {
        val directory = draftDirectory(draftId)
        rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
        rejectSymbolicLink(directory, "下書きフォルダ")
        val record = draftRecordPath(draftId)
        rejectSymbolicLink(record, "下書き記録")
        return Files.isRegularFile(record, NOFOLLOW_LINKS)
    }

    private fun draftMaskStateDirectory(draftId: DraftId) = draftDirectory(draftId).resolve(DRAFT_MASK_STATE_DIRECTORY)

    private fun draftMaskStatePath(draftId: DraftId) = draftMaskStateDirectory(draftId).resolve(DRAFT_MASK_STATE_FILE_NAME)

    private fun currentVersionPath(jobId: JobId) = jobDirectory(jobId).resolve(CURRENT_VERSION_FILE_NAME)

    private fun deleteTree(root: Path) {
        if (!Files.exists(root, NOFOLLOW_LINKS)) return
        Files.walkFileTree(root, object : SimpleFileVisitor<Path>() {
            override fun visitFile(file: Path, attrs: BasicFileAttributes): FileVisitResult {
                Files.deleteIfExists(file)
                return FileVisitResult.CONTINUE
            }

            override fun postVisitDirectory(directory: Path, failure: IOException?): FileVisitResult {
                if (failure != null) throw failure
                Files.deleteIfExists(directory)
                return FileVisitResult.CONTINUE
            }
        })
    }

    private fun collectUnregisteredJobFiles(
        jobId: JobId,
        document: PersistedJobDocument,
        findings: MutableList<StartupStorageFinding>
    ) {
        val directory = jobDirectory(jobId)
        val expected = buildSet {
            add("job.json")
            add(CURRENT_VERSION_FILE_NAME)
            add("$DRAFT_MASK_STATE_DIRECTORY/$DRAFT_MASK_STATE_FILE_NAME")
            document.results.forEach { add(it.outputReference) }
        }

        try {
            Files.walkFileTree(directory, object : SimpleFileVisitor<Path>() {
                override fun visitFile(file: Path, attributes: BasicFileAttributes): FileVisitResult {
                    val relative = directory.relativize(file).toString().replace('\\', '/')
                    val knownSidecar = isGeneratedInputSidecar(relative) || isQualityComparisonRecord(relative)
                    val registered = !attributes.isSymbolicLink && attributes.isRegularFile &&
                        (relative in expected || knownSidecar)
                    if (!registered) findings += StartupStorageFinding.UnregisteredFile(relativeStoragePath(file))
                    return FileVisitResult.CONTINUE
                }

                override fun visitFileFailed(file: Path, failure: IOException): FileVisitResult {
                    findings += StartupStorageFinding.UnreadableJob(relativeStoragePath(directory))
                    return FileVisitResult.CONTINUE
                }
            })
        } catch (_: Exception) {
            findings += StartupStorageFinding.UnreadableJob(relativeStoragePath(directory))
        }
    }

    private fun collectUnregistered(entry: Path, findings: MutableList<StartupStorageFinding>) {
        if (Files.isSymbolicLink(entry) || !Files.isDirectory(entry, NOFOLLOW_LINKS)) {
            findings += StartupStorageFinding.UnregisteredFile(relativeStoragePath(entry))
            return
        }
        try {
            Files.walkFileTree(entry, object : SimpleFileVisitor<Path>() {
                override fun visitFile(file: Path, attributes: BasicFileAttributes): FileVisitResult {
                    findings += StartupStorageFinding.UnregisteredFile(relativeStoragePath(file))
                    return FileVisitResult.CONTINUE
                }

                override fun visitFileFailed(file: Path, failure: IOException): FileVisitResult {
                    findings += StartupStorageFinding.UnregisteredFile(relativeStoragePath(file))
                    return FileVisitResult.CONTINUE
                }
            })
        } catch (_: Exception) {
            findings += StartupStorageFinding.UnregisteredFile(relativeStoragePath(entry))
        }
    }

    private fun isGeneratedInputSidecar(relative: String): Boolean =
        GENERATED_INPUT_SIDECAR.matches(relative)

    private fun isQualityComparisonRecord(relative: String): Boolean =
        relative.startsWith("quality-comparisons/") && relative.endsWith(".json") &&
            relative.count { it == '/' } == 1

    private fun relativeStoragePath(path: Path): String =
        root.relativize(path.toAbsolutePath().normalize()).toString().replace('\\', '/')

    private fun isPng(bytes: ByteArray): Boolean =
        bytes.size >= PNG_SIGNATURE.size && PNG_SIGNATURE.indices.all { bytes[it] == PNG_SIGNATURE[it] }

    private fun GeneratedInputConditions.toPersisted(id: GeneratedInputId, jobId: JobId) =
        PersistedGeneratedInputRecord(
            schemaVersion = GENERATED_INPUT_SCHEMA_VERSION,
            generatedInputId = id.value.toString(),
            jobId = jobId.value.toString(),
            sourceImageReference = sourceImage.value,
            confirmedMaskReference = confirmedMask.value,
            cropRectangle = cropRectangle,
            outputWidth = outputWidth,
            outputHeight = outputHeight,
            transformContractVersion = transformContractVersion,
            backgroundRgb = backgroundRgb,
            foregroundRatio = foregroundRatio,
            alphaCompositingRule = alphaCompositingRule,
            generatedImageReference = "$GENERATED_INPUTS_DIRECTORY/${id.value}/$IMAGE_FILE_NAME"
        )

    private fun PersistedGeneratedInputRecord.toConditions() = try {
        GeneratedInputConditions(
            sourceImage = ImageReference(sourceImageReference),
            confirmedMask = ConfirmedMaskReference(confirmedMaskReference),
            cropRectangle = cropRectangle,
            outputWidth = outputWidth,
            outputHeight = outputHeight,
            transformContractVersion = transformContractVersion,
            backgroundRgb = backgroundRgb,
            foregroundRatio = foregroundRatio,
            alphaCompositingRule = alphaCompositingRule
        )
    } catch (failure: IllegalArgumentException) {
        throw IOException("派生入力記録の変換条件が不正: ${generatedInputId}", failure)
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
        inputVersionId = inputVersionId?.value?.toString(),
        operationConditions = operationConditions,
        status = status.name,
        resultId = resultId?.value?.toString(),
        cancellationRequested = cancellationRequested,
        failureReason = failureReason?.code
    )

    private fun PersistedExecution.toDomain() = JobExecution.restore(
        id = ExecutionId(UUID.fromString(executionId)),
        jobId = JobId(UUID.fromString(jobId)),
        input = input.toDomain(),
        processingKind = ProcessingKind(processingKind),
        inputVersionId = inputVersionId?.let { ResultId(UUID.fromString(it)) },
        operationConditions = operationConditions,
        status = ExecutionStatus.valueOf(status),
        resultId = resultId?.let { ResultId(UUID.fromString(it)) },
        cancellationRequested = cancellationRequested,
        failureReason = ExecutionFailureReason.fromCode(failureReason)
    )

    private fun AvailableResult.toPersisted() = PersistedResult(
        resultId = id.value.toString(),
        jobId = jobId.value.toString(),
        executionId = executionId.value.toString(),
        outputReference = output.value,
        outputFormatIdentifier = outputFormatIdentifier,
        appliedConditions = appliedConditions.toMap()
    )

    private fun PersistedResult.toDomain(execution: PersistedExecution) = AvailableResult(
        id = ResultId(UUID.fromString(resultId)),
        jobId = JobId(UUID.fromString(jobId)),
        executionId = ExecutionId(UUID.fromString(executionId)),
        output = FinalizedOutputReference(outputReference),
        inputVersionId = execution.inputVersionId?.let { ResultId(UUID.fromString(it)) },
        processingKind = ProcessingKind(execution.processingKind),
        operationConditions = execution.operationConditions,
        outputFormatIdentifier = outputFormatIdentifier,
        appliedConditions = appliedConditions
    )

    private data class PersistedJobDocument(
        val schemaVersion: Int,
        val jobId: String,
        val input: PersistedInput,
        val createdAt: String? = null,
        val executions: List<PersistedExecution> = emptyList(),
        val results: List<PersistedResult> = emptyList()
    )

    private data class PersistedCurrentVersion(val versionId: String)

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
        val inputVersionId: String? = null,
        val operationConditions: Map<String, String> = emptyMap(),
        val status: String,
        val resultId: String?,
        val cancellationRequested: Boolean,
        val failureReason: String? = null
    )

    private data class PersistedResult(
        val resultId: String,
        val jobId: String,
        val executionId: String,
        val outputReference: String,
        val outputFormatIdentifier: String? = null,
        val appliedConditions: Map<String, String> = emptyMap()
    )

    private companion object {
        const val LEGACY_SCHEMA_VERSION = 1
        const val PREVIOUS_SCHEMA_VERSION = 2
        const val SCHEMA_VERSION = 3
        const val GENERATED_INPUT_SCHEMA_VERSION = 1
        const val GENERATED_INPUTS_DIRECTORY = "generated-inputs"
        const val IMAGE_FILE_NAME = "image.png"
        const val QUALITY_COMPARISONS_DIRECTORY = "quality-comparisons"
        const val QUALITY_COMPARISON_SCHEMA_VERSION = 1
        private val COMPARISON_ID = Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
        private val QUALITY_COMPARISON_STATUSES = setOf("completed", "failed", "cancelled", "not_reached", "unconfirmed")
        const val RECORD_FILE_NAME = "record.json"
        const val CURRENT_VERSION_FILE_NAME = "current-version.json"
        const val DRAFT_MASK_STATE_DIRECTORY = "draft-mask"
        const val DRAFT_MASK_STATE_FILE_NAME = "state.bin"
        const val DRAFT_RECORD_FILE_NAME = "draft.json"
        const val DRAFTS_DIRECTORY = "drafts"
        val GENERATED_INPUT_SIDECAR = Regex(
            "generated-inputs/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/(image\\.png|record\\.json)"
        )
        val PNG_SIGNATURE = byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)
    }
}
