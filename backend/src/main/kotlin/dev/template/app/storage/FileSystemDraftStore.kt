package dev.template.app.storage

import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.DraftInputImage
import dev.template.app.job.DraftInputAssets
import dev.template.app.job.DraftRecord
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobRepository
import dev.template.app.job.InputImageAnnotation
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.util.Comparator
import java.util.UUID
import javax.imageio.ImageIO
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

/** 下書きと入力実体をルート直下に永続化し、ジョブ領域から独立させる。 */
class FileSystemDraftStore(
    root: Path,
    private val jobs: JobRepository,
    private val jobInputAssets: JobInputAssetRepository,
    private val writes: DraftWriteCoordinator = DraftFileWriteCoordinator(root),
    private val mapper: ObjectMapper = jacksonObjectMapper(),
    private val atomicFileWriter: AtomicFileWriter = NioAtomicFileWriter(),
    private val atomicDirectoryRegistrar: AtomicDirectoryRegistrar = NioAtomicDirectoryRegistrar(),
    private val nextDraftId: () -> DraftId = { DraftId(UUID.randomUUID()) },
    private val deleteConfirmedDraftDirectory: (Path) -> Unit = { directory ->
        Files.walk(directory).use { paths -> paths.sorted(Comparator.reverseOrder()).forEach(Files::delete) }
    }
) : DraftRepository {
    private val root = root.toAbsolutePath().normalize()
    private val draftsDirectory = this.root.resolve(DRAFTS_DIRECTORY)
    private val currentDraftMonitor = Any()

    override fun createFromImage(image: DraftImageImport): DraftRecord {
        val snapshot = DraftImageImport(image.originalFile, image.orientedImagePng, image.width, image.height)
        validatePng(snapshot.orientedImagePng, snapshot.width, snapshot.height)
        return createDraft(
            originalFile = snapshot.originalFile,
            orientedImagePng = snapshot.orientedImagePng,
            confirmedMaskPng = null,
            width = snapshot.width,
            height = snapshot.height
        )
    }

    override fun createFromJob(jobId: JobId): DraftRecord {
        val source = jobs.findById(jobId) ?: throw NoSuchElementException("コピー元ジョブが見つからない: $jobId")
        val assets = jobInputAssets.findByJobId(jobId)
            ?: throw NoSuchElementException("コピー元ジョブの画像・確定マスク実体が見つからない: $jobId")
        validatePng(assets.orientedImagePng, assets.width, assets.height)
        validatePng(assets.confirmedMaskPng, assets.width, assets.height, grayscale = true)
        return createDraft(
            originalFile = assets.originalFile,
            orientedImagePng = assets.orientedImagePng,
            confirmedMaskPng = assets.confirmedMaskPng,
            width = assets.width,
            height = assets.height,
            annotation = source.input.annotation
        )
    }

    override fun readInputImage(draftId: DraftId): DraftInputImage? = writes.withDraftWriteLock(draftId) {
        val draft = readDraft(draftId) ?: return@withDraftWriteLock null
        val path = draftDirectory(draftId).resolve(ORIENTED_IMAGE_FILE)
        rejectSymbolicLink(path, "向き補正後の下書き画像")
        if (!Files.isRegularFile(path, NOFOLLOW_LINKS)) throw IOException("下書き画像が通常ファイルではない: $path")
        val bytes = Files.readAllBytes(path)
        validatePng(bytes, draft.width, draft.height)
        DraftInputImage(bytes, draft.width, draft.height)
    }

    override fun readInputAssets(draftId: DraftId): DraftInputAssets? = writes.withDraftWriteLock(draftId) {
        val draft = readDraft(draftId) ?: return@withDraftWriteLock null
        val directory = draftDirectory(draftId)
        val originalPath = directory.resolve(ORIGINAL_FILE)
        val orientedPath = directory.resolve(ORIENTED_IMAGE_FILE)
        rejectSymbolicLink(originalPath, "下書き元画像")
        rejectSymbolicLink(orientedPath, "向き補正後の下書き画像")
        if (!Files.isRegularFile(originalPath, NOFOLLOW_LINKS)) throw IOException("下書き元画像が通常ファイルではない: $originalPath")
        if (!Files.isRegularFile(orientedPath, NOFOLLOW_LINKS)) throw IOException("下書き画像が通常ファイルではない: $orientedPath")
        val original = Files.readAllBytes(originalPath)
        val oriented = Files.readAllBytes(orientedPath)
        require(original.isNotEmpty()) { "下書き元画像が空である" }
        validatePng(oriented, draft.width, draft.height)
        DraftInputAssets(original, oriented, draft.width, draft.height)
    }

    override fun readConfirmedMask(draftId: DraftId): ByteArray? = writes.withDraftWriteLock(draftId) {
        val draft = readDraft(draftId) ?: return@withDraftWriteLock null
        if (draft.confirmedMask == null) return@withDraftWriteLock null
        val path = draftDirectory(draftId).resolve(CONFIRMED_MASK_FILE)
        rejectSymbolicLink(path, "下書き確定マスク")
        if (!Files.isRegularFile(path, NOFOLLOW_LINKS)) throw IOException("下書き確定マスクが通常ファイルではない: $path")
        val bytes = Files.readAllBytes(path)
        validatePng(bytes, draft.width, draft.height, grayscale = true)
        bytes
    }

    override fun findById(draftId: DraftId): DraftRecord? = writes.withDraftWriteLock(draftId) { readDraft(draftId) }

    override fun updateAnnotation(draftId: DraftId, annotation: String?): DraftRecord =
        writes.withDraftWriteLock(draftId) {
            val normalized = InputImageAnnotation.normalize(annotation)
            val metadata = readDraftMetadata(draftId) ?: throw NoSuchElementException("下書きが見つからない: $draftId")
            if (readConfirmationReceipt(draftId) != null || metadata.confirmedJobId != null) {
                throw NoSuchElementException("下書きが見つからない: $draftId")
            }
            val updated = metadata.copy(annotation = normalized)
            atomicFileWriter.replace(
                draftDirectory(draftId).resolve(DRAFT_RECORD_FILE),
                mapper.writeValueAsBytes(updated)
            )
            updated.toDraftRecord(draftId)
        }

    override fun currentDraftId(): DraftId? {
        val draftId = readCurrentDraftIdRecord() ?: return null
        // 確定・削除済み下書きは復元対象として返さない。記録自体は自動修復しない。
        return findById(draftId)?.id
    }

    private fun readCurrentDraftIdRecord(): DraftId? {
        val path = currentDraftPath
        rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
        rejectSymbolicLink(path, "現在の下書き記録")
        if (!Files.exists(path, NOFOLLOW_LINKS)) return null
        if (!Files.isRegularFile(path, NOFOLLOW_LINKS)) throw IOException("現在の下書き記録が通常ファイルではない: $path")
        val persisted = try {
            mapper.readValue(Files.readAllBytes(path), PersistedCurrentDraft::class.java)
        } catch (failure: Exception) {
            throw IOException("現在の下書き記録を読み取れない。元の記録を保持する: $path", failure)
        }
        if (persisted.schemaVersion != SCHEMA_VERSION) throw IOException("現在の下書き記録の版が一致しない: $path")
        return try {
            DraftId(UUID.fromString(persisted.draftId))
        } catch (failure: IllegalArgumentException) {
            throw IOException("現在の下書きIDが不正である: $path", failure)
        }
    }

    override fun findConfirmedJobId(draftId: DraftId): JobId? = writes.withDraftWriteLock(draftId) {
        readConfirmationReceipt(draftId)?.let { return@withDraftWriteLock it }
        readDraftMetadata(draftId)?.confirmedJobId?.let(::parseJobId)
    }

    override fun reserveConfirmationJobId(draftId: DraftId, proposedJobId: JobId): JobId = writes.withDraftWriteLock(draftId) {
        readConfirmationReceipt(draftId)?.let { return@withDraftWriteLock it }
        val metadata = readDraftMetadata(draftId) ?: throw NoSuchElementException("下書きが見つからない: $draftId")
        metadata.confirmedJobId?.let { return@withDraftWriteLock parseJobId(it) }
        metadata.pendingJobId?.let { return@withDraftWriteLock parseJobId(it) }
        atomicFileWriter.replace(
            draftDirectory(draftId).resolve(DRAFT_RECORD_FILE),
            mapper.writeValueAsBytes(metadata.copy(pendingJobId = proposedJobId.value.toString()))
        )
        proposedJobId
    }

    override fun recordConfirmedJobId(draftId: DraftId, jobId: JobId) = writes.withDraftWriteLock(draftId) {
        val receipt = readConfirmationReceipt(draftId)
        if (receipt != null) {
            if (receipt != jobId) throw IOException("下書きの確定済みジョブIDが一致しない: $draftId")
            return@withDraftWriteLock
        }
        val metadata = readDraftMetadata(draftId) ?: throw NoSuchElementException("下書きが見つからない: $draftId")
        val existing = metadata.confirmedJobId?.let(::parseJobId)
        if (existing != null) {
            if (existing != jobId) throw IOException("下書きの確定済みジョブIDが一致しない: $draftId")
            return@withDraftWriteLock
        }
        val pending = metadata.pendingJobId?.let(::parseJobId)
        if (pending != null && pending != jobId) throw IOException("下書きの確定試行ジョブIDが一致しない: $draftId")
        atomicFileWriter.replace(
            draftDirectory(draftId).resolve(DRAFT_RECORD_FILE),
            mapper.writeValueAsBytes(metadata.copy(confirmedJobId = jobId.value.toString(), pendingJobId = null))
        )
    }

    override fun deleteConfirmedDraft(draftId: DraftId, jobId: JobId) = writes.withDraftWriteLock(draftId) {
        val receipt = readConfirmationReceipt(draftId)
        val metadata = if (receipt == null) readDraftMetadata(draftId) else null
        val recordedId = receipt ?: metadata?.confirmedJobId?.let(::parseJobId)
        if (recordedId != jobId) throw IOException("下書きの確定済みジョブIDが一致しない: $draftId")

        // 下書き本体の削除が途中で失敗しても、再試行で同じジョブIDを返せるよう先に記録する。
        writeConfirmationReceipt(draftId, jobId)
        clearCurrentDraftIfMatches(draftId)
        val directory = draftDirectory(draftId)
        rejectSymbolicLink(directory, "下書きフォルダ")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) return@withDraftWriteLock
        if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) throw IOException("下書き保存先が通常フォルダではない: $directory")
        deleteConfirmedDraftDirectory(directory)
    }

    override fun delete(draftId: DraftId) = writes.withDraftWriteLock(draftId) {
        prepareDraftsDirectory()
        val directory = draftDirectory(draftId)
        rejectSymbolicLink(directory, "下書きフォルダ")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) throw NoSuchElementException("下書きが見つからない: $draftId")
        if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) throw IOException("下書き保存先が通常フォルダではない: $directory")
        clearCurrentDraftIfMatches(draftId)
        Files.walk(directory).use { paths -> paths.sorted(Comparator.reverseOrder()).forEach(Files::delete) }
    }

    private fun createDraft(
        originalFile: ByteArray,
        orientedImagePng: ByteArray,
        confirmedMaskPng: ByteArray?,
        width: Int,
        height: Int,
        annotation: String? = null
    ): DraftRecord {
        val originalSnapshot = originalFile.copyOf()
        val orientedSnapshot = orientedImagePng.copyOf()
        val maskSnapshot = confirmedMaskPng?.copyOf()
        require(originalSnapshot.isNotEmpty()) { "元画像ファイルを空にできない" }
        validatePng(orientedSnapshot, width, height)
        maskSnapshot?.let { validatePng(it, width, height, grayscale = true) }
        val draftId = nextDraftId()
        val record = DraftRecord(
            id = draftId,
            image = ImageReference("$DRAFTS_DIRECTORY/${draftId.value}/$ORIGINAL_FILE"),
            confirmedMask = maskSnapshot?.let { ConfirmedMaskReference("$DRAFTS_DIRECTORY/${draftId.value}/$CONFIRMED_MASK_FILE") },
            width = width,
            height = height,
            annotation = annotation
        )

        return writes.withDraftWriteLock(draftId) {
            prepareDraftsDirectory()
            if (readConfirmationReceipt(draftId) != null) throw IOException("確定済み下書きIDは再利用できない: $draftId")
            val staging = Files.createTempDirectory(draftsDirectory, ".pending-")
            val destination = draftDirectory(draftId)
            try {
                atomicFileWriter.replace(staging.resolve(ORIGINAL_FILE), originalSnapshot)
                atomicFileWriter.replace(staging.resolve(ORIENTED_IMAGE_FILE), orientedSnapshot)
                if (maskSnapshot != null) atomicFileWriter.replace(staging.resolve(CONFIRMED_MASK_FILE), maskSnapshot)
                val metadata = PersistedDraft(
                    SCHEMA_VERSION,
                    draftId.value.toString(),
                    width,
                    height,
                    maskSnapshot != null,
                    annotation = annotation
                )
                atomicFileWriter.replace(staging.resolve(DRAFT_RECORD_FILE), mapper.writeValueAsBytes(metadata))
                atomicDirectoryRegistrar.register(staging, destination)
                try {
                    writeCurrentDraftId(draftId)
                } catch (failure: Throwable) {
                    deleteTree(destination, failure)
                    throw failure
                }
                record
            } catch (failure: Throwable) {
                if (Files.exists(staging, NOFOLLOW_LINKS)) deleteTree(staging, failure)
                throw failure
            }
        }
    }

    private fun readDraft(draftId: DraftId): DraftRecord? {
        // 確定済み下書きは、削除処理中も編集対象として公開しない。
        if (readConfirmationReceipt(draftId) != null) return null
        val metadata = readDraftMetadata(draftId) ?: return null
        if (metadata.confirmedJobId != null) return null
        return metadata.toDraftRecord(draftId)
    }

    private fun readDraftMetadata(draftId: DraftId): PersistedDraft? {
        val directory = draftDirectory(draftId)
        rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
        rejectSymbolicLink(directory, "下書きフォルダ")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) return null
        if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) throw IOException("下書き保存先が通常フォルダではない: $directory")
        val metadataPath = directory.resolve(DRAFT_RECORD_FILE)
        rejectSymbolicLink(metadataPath, "下書き記録")
        if (!Files.isRegularFile(metadataPath, NOFOLLOW_LINKS)) throw IOException("下書き記録が通常ファイルではない: $metadataPath")
        val metadata = try {
            mapper.readValue(Files.readAllBytes(metadataPath), PersistedDraft::class.java)
        } catch (failure: Exception) {
            throw IOException("下書き記録を読み取れない。自動修復せず元の記録を保持する: $metadataPath", failure)
        }
        if (metadata.schemaVersion != SCHEMA_VERSION || metadata.draftId != draftId.value.toString()) {
            throw IOException("下書き記録と保存先が一致しない: $metadataPath")
        }
        if (metadata.width <= 0 || metadata.height <= 0) throw IOException("下書き画像寸法が不正: $metadataPath")
        metadata.confirmedJobId?.let { parseJobId(it) }
        metadata.pendingJobId?.let { parseJobId(it) }
        return metadata
    }

    private fun PersistedDraft.toDraftRecord(draftId: DraftId) = DraftRecord(
        id = draftId,
        image = ImageReference("$DRAFTS_DIRECTORY/${draftId.value}/$ORIGINAL_FILE"),
        confirmedMask = if (hasConfirmedMask) {
            ConfirmedMaskReference("$DRAFTS_DIRECTORY/${draftId.value}/$CONFIRMED_MASK_FILE")
        } else null,
        width = width,
        height = height,
        confirmedJobId = confirmedJobId?.let(::parseJobId),
        pendingJobId = pendingJobId?.let(::parseJobId),
        annotation = annotation
    )

    private fun writeConfirmationReceipt(draftId: DraftId, jobId: JobId) {
        val current = readConfirmationReceipt(draftId)
        if (current != null) {
            if (current != jobId) throw IOException("下書きの確定レシートが一致しない: $draftId")
            return
        }
        prepareDraftsDirectory()
        val receiptDirectory = confirmationReceiptsDirectory
        rejectSymbolicLink(receiptDirectory, "下書き確定レシートフォルダ")
        Files.createDirectories(receiptDirectory)
        rejectSymbolicLink(receiptDirectory, "下書き確定レシートフォルダ")
        val receipt = PersistedConfirmationReceipt(SCHEMA_VERSION, draftId.value.toString(), jobId.value.toString())
        atomicFileWriter.replace(confirmationReceiptPath(draftId), mapper.writeValueAsBytes(receipt))
    }

    private fun writeCurrentDraftId(draftId: DraftId) {
        synchronized(currentDraftMonitor) {
            rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
            rejectSymbolicLink(currentDraftPath, "現在の下書き記録")
            val persisted = PersistedCurrentDraft(SCHEMA_VERSION, draftId.value.toString())
            atomicFileWriter.replace(currentDraftPath, mapper.writeValueAsBytes(persisted))
        }
    }

    private fun clearCurrentDraftIfMatches(draftId: DraftId) {
        synchronized(currentDraftMonitor) {
            val current = readCurrentDraftIdRecord() ?: return
            if (current != draftId) return
            rejectSymbolicLink(currentDraftPath, "現在の下書き記録")
            Files.deleteIfExists(currentDraftPath)
        }
    }

    private fun readConfirmationReceipt(draftId: DraftId): JobId? {
        val receiptDirectory = confirmationReceiptsDirectory
        rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
        rejectSymbolicLink(receiptDirectory, "下書き確定レシートフォルダ")
        val path = confirmationReceiptPath(draftId)
        rejectSymbolicLink(path, "下書き確定レシート")
        if (!Files.exists(path, NOFOLLOW_LINKS)) return null
        if (!Files.isRegularFile(path, NOFOLLOW_LINKS)) throw IOException("下書き確定レシートが通常ファイルではない: $path")
        val receipt = try {
            mapper.readValue(Files.readAllBytes(path), PersistedConfirmationReceipt::class.java)
        } catch (failure: Exception) {
            throw IOException("下書き確定レシートを読み取れない: $path", failure)
        }
        if (receipt.schemaVersion != SCHEMA_VERSION || receipt.draftId != draftId.value.toString()) {
            throw IOException("下書き確定レシートと保存先が一致しない: $path")
        }
        return parseJobId(receipt.jobId)
    }

    private fun parseJobId(value: String): JobId = try {
        JobId(UUID.fromString(value))
    } catch (failure: IllegalArgumentException) {
        throw IOException("下書きの確定済みジョブIDが不正である", failure)
    }

    private fun prepareDraftsDirectory() {
        rejectSymbolicLink(root, "管理ルート")
        rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
        if (Files.exists(draftsDirectory, NOFOLLOW_LINKS) && !Files.isDirectory(draftsDirectory, NOFOLLOW_LINKS)) {
            throw IOException("下書き保存先が通常フォルダではない: $draftsDirectory")
        }
        Files.createDirectories(draftsDirectory)
        rejectSymbolicLink(draftsDirectory, "下書き管理フォルダ")
    }

    private fun validatePng(bytes: ByteArray, width: Int, height: Int, grayscale: Boolean = false) {
        require(bytes.size >= PNG_SIGNATURE.size && bytes.copyOfRange(0, PNG_SIGNATURE.size).contentEquals(PNG_SIGNATURE)) {
            "向き補正後の画像と確定マスクはPNGでなければならない"
        }
        val decoded = try {
            ImageIO.read(bytes.inputStream())
        } catch (failure: Exception) {
            throw IllegalArgumentException("PNGを読み取れない", failure)
        } ?: throw IllegalArgumentException("PNGを読み取れない")
        require(decoded.width == width && decoded.height == height) { "PNGの寸法が記録と一致しない" }
        if (grayscale) require(decoded.colorModel.numColorComponents == 1) { "確定マスクはグレースケールPNGでなければならない" }
    }

    private fun rejectSymbolicLink(path: Path, label: String) {
        if (Files.isSymbolicLink(path)) throw IOException("${label}がシンボリックリンクである: $path")
    }

    private fun deleteTree(path: Path, originalFailure: Throwable) {
        try {
            if (!Files.exists(path, NOFOLLOW_LINKS)) return
            Files.walk(path).use { paths -> paths.sorted(Comparator.reverseOrder()).forEach(Files::delete) }
        } catch (cleanupFailure: Throwable) {
            originalFailure.addSuppressed(cleanupFailure)
        }
    }

    private fun draftDirectory(draftId: DraftId) = draftsDirectory.resolve(draftId.value.toString())
    private val confirmationReceiptsDirectory get() = draftsDirectory.resolve(CONFIRMATION_RECEIPTS_DIRECTORY)
    private fun confirmationReceiptPath(draftId: DraftId) = confirmationReceiptsDirectory.resolve("${draftId.value}.json")
    private val currentDraftPath get() = draftsDirectory.resolve(CURRENT_DRAFT_FILE)

    private data class PersistedDraft(
        val schemaVersion: Int,
        val draftId: String,
        val width: Int,
        val height: Int,
        val hasConfirmedMask: Boolean,
        val confirmedJobId: String? = null,
        val pendingJobId: String? = null,
        val annotation: String? = null
    )

    private data class PersistedConfirmationReceipt(
        val schemaVersion: Int,
        val draftId: String,
        val jobId: String
    )

    private data class PersistedCurrentDraft(val schemaVersion: Int, val draftId: String)

    private companion object {
        const val DRAFTS_DIRECTORY = "drafts"
        const val DRAFT_RECORD_FILE = "draft.json"
        const val ORIGINAL_FILE = "original.bin"
        const val ORIENTED_IMAGE_FILE = "oriented-image.png"
        const val CONFIRMED_MASK_FILE = "confirmed-mask.png"
        const val CONFIRMATION_RECEIPTS_DIRECTORY = ".confirmed"
        const val CURRENT_DRAFT_FILE = ".current.json"
        const val SCHEMA_VERSION = 1
        val PNG_SIGNATURE = byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)
    }
}
