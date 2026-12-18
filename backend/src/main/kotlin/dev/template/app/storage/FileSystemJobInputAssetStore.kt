package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.DraftImageImport
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobInputAssets
import dev.template.app.job.JobInputSnapshot
import dev.template.app.job.JobRecord
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.util.Comparator
import java.util.UUID
import javax.imageio.ImageIO
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

/** ジョブが所有する元画像・向き補正済み画像・確定マスクの実体を保存する。 */
class FileSystemJobInputAssetStore(
    root: Path,
    private val jobs: JobRepository,
    private val writes: JobWriteCoordinator = JobFileWriteCoordinator(root),
    private val mapper: ObjectMapper = jacksonObjectMapper(),
    private val atomicFileWriter: AtomicFileWriter = NioAtomicFileWriter(),
    private val atomicDirectoryRegistrar: AtomicDirectoryRegistrar = NioAtomicDirectoryRegistrar()
) : JobInputAssetRepository {
    private val root = root.toAbsolutePath().normalize()
    private val jobsDirectory = this.root.resolve("jobs")

    override fun storeForJob(jobId: JobId, assets: JobInputAssets): JobRecord = writes.withJobWriteLock(jobId) {
        val current = jobs.findById(jobId) ?: throw NoSuchElementException("所有ジョブが見つからない: $jobId")
        require(!referencesStoredInputAssets(current)) { "ジョブ入力はすでに実体を所有している: $jobId" }
        validatePng(assets.orientedImagePng, assets.width, assets.height, "向き補正後の画像")
        validatePng(assets.confirmedMaskPng, assets.width, assets.height, "確定マスク", grayscale = true)

        val jobDirectory = jobDirectory(jobId)
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        rejectSymbolicLink(jobDirectory, "ジョブフォルダ")
        if (!Files.isDirectory(jobDirectory, NOFOLLOW_LINKS)) throw NoSuchElementException("所有ジョブフォルダがない: $jobId")

        val assetsDirectory = inputAssetsDirectory(jobId)
        rejectSymbolicLink(assetsDirectory, "ジョブ入力資産フォルダ")
        if (Files.exists(assetsDirectory, NOFOLLOW_LINKS) && !Files.isDirectory(assetsDirectory, NOFOLLOW_LINKS)) {
            throw IOException("ジョブ入力資産の保存先が通常のフォルダではない: $assetsDirectory")
        }
        Files.createDirectories(assetsDirectory)
        rejectSymbolicLink(assetsDirectory, "ジョブ入力資産フォルダ")

        val assetId = UUID.randomUUID()
        val staging = Files.createTempDirectory(assetsDirectory, ".pending-")
        val destination = assetsDirectory.resolve(assetId.toString())
        try {
            atomicFileWriter.replace(staging.resolve(ORIGINAL_FILE), assets.originalFile)
            atomicFileWriter.replace(staging.resolve(ORIENTED_IMAGE_FILE), assets.orientedImagePng)
            atomicFileWriter.replace(staging.resolve(CONFIRMED_MASK_FILE), assets.confirmedMaskPng)
            atomicFileWriter.replace(
                staging.resolve(RECORD_FILE),
                mapper.writeValueAsBytes(PersistedJobInputAssets(SCHEMA_VERSION, assetId.toString(), assets.width, assets.height))
            )
            atomicDirectoryRegistrar.register(staging, destination)

            val relativeBase = "jobs/${jobId.value}/$INPUT_ASSETS_DIRECTORY/$assetId"
            val updated = current.copy(
                input = JobInputSnapshot(
                    image = ImageReference("$relativeBase/$ORIGINAL_FILE"),
                    confirmedMask = ConfirmedMaskReference("$relativeBase/$CONFIRMED_MASK_FILE"),
                    annotation = current.input.annotation
                )
            )
            try {
                jobs.save(updated)
            } catch (failure: Throwable) {
                deleteTree(destination, failure)
                throw failure
            }
            updated
        } catch (failure: Throwable) {
            if (Files.exists(staging, NOFOLLOW_LINKS)) deleteTree(staging, failure)
            throw failure
        }
    }

    override fun findByJobId(jobId: JobId): JobInputAssets? {
        val job = jobs.findById(jobId) ?: return null
        val references = parseAssetReferences(job) ?: return null
        val assetDirectory = inputAssetsDirectory(jobId).resolve(references.assetId)
        rejectSymbolicLink(jobsDirectory, "ジョブ管理フォルダ")
        rejectSymbolicLink(jobDirectory(jobId), "ジョブフォルダ")
        rejectSymbolicLink(inputAssetsDirectory(jobId), "ジョブ入力資産フォルダ")
        rejectSymbolicLink(assetDirectory, "ジョブ入力資産")

        val metadataPath = assetDirectory.resolve(RECORD_FILE)
        rejectSymbolicLink(metadataPath, "ジョブ入力資産記録")
        if (!Files.isRegularFile(metadataPath, NOFOLLOW_LINKS)) throw IOException("ジョブ入力資産記録がない: $metadataPath")
        val metadata = try {
            mapper.readValue(Files.readAllBytes(metadataPath), PersistedJobInputAssets::class.java)
        } catch (failure: Exception) {
            throw IOException("ジョブ入力資産記録を読み取れない: $metadataPath", failure)
        }
        if (metadata.schemaVersion != SCHEMA_VERSION || metadata.assetId != references.assetId) {
            throw IOException("ジョブ入力資産記録と参照が一致しない: $metadataPath")
        }

        val originalPath = assetDirectory.resolve(ORIGINAL_FILE)
        val orientedPath = assetDirectory.resolve(ORIENTED_IMAGE_FILE)
        val maskPath = assetDirectory.resolve(CONFIRMED_MASK_FILE)
        listOf(originalPath, orientedPath, maskPath).forEach { path ->
            rejectSymbolicLink(path, "ジョブ入力実体")
            if (!Files.isRegularFile(path, NOFOLLOW_LINKS)) throw IOException("ジョブ入力実体がない: $path")
        }
        val orientedBytes = Files.readAllBytes(orientedPath)
        val maskBytes = Files.readAllBytes(maskPath)
        validatePng(orientedBytes, metadata.width, metadata.height, "向き補正後の画像")
        validatePng(maskBytes, metadata.width, metadata.height, "確定マスク", grayscale = true)
        return JobInputAssets(
            originalFile = Files.readAllBytes(originalPath),
            orientedImagePng = orientedBytes,
            confirmedMaskPng = maskBytes,
            width = metadata.width,
            height = metadata.height
        )
    }

    private fun parseAssetReferences(job: JobRecord): AssetReferences? {
        val original = parseReference(job.input.image.value, job.id, ORIGINAL_FILE)
        val mask = parseReference(job.input.confirmedMask.value, job.id, CONFIRMED_MASK_FILE)
        if (original == null && mask == null) return null
        if (original == null || mask == null) throw IOException("ジョブ画像と確定マスクの保存参照がそろっていない: ${job.id}")
        if (original != mask) throw IOException("ジョブ画像と確定マスクの所有資産が一致しない: ${job.id}")
        return AssetReferences(original)
    }

    private fun parseReference(reference: String, jobId: JobId, expectedFile: String): String? {
        val parts = reference.split('/')
        if (parts.size != 5 || parts[0] != "jobs" || parts[1] != jobId.value.toString() ||
            parts[2] != INPUT_ASSETS_DIRECTORY || parts[4] != expectedFile
        ) return null
        return parts[3].takeIf(UUID_TEXT::matches)?.also { value ->
            if (!runCatching { UUID.fromString(value) }.isSuccess) throw IOException("ジョブ入力資産IDが不正: $reference")
        }
    }

    private fun referencesStoredInputAssets(job: JobRecord): Boolean = parseAssetReferences(job) != null

    private fun validatePng(bytes: ByteArray, width: Int, height: Int, label: String, grayscale: Boolean = false) {
        require(bytes.isNotEmpty()) { "${label}を空にできない" }
        require(bytes.size >= PNG_SIGNATURE.size && bytes.copyOfRange(0, PNG_SIGNATURE.size).contentEquals(PNG_SIGNATURE)) {
            "${label}はPNGでなければならない"
        }
        val decoded = try {
            ImageIO.read(bytes.inputStream())
        } catch (failure: Exception) {
            throw IllegalArgumentException("${label}をPNGとして読み取れない", failure)
        } ?: throw IllegalArgumentException("${label}をPNGとして読み取れない")
        require(decoded.width == width && decoded.height == height) { "${label}の寸法が記録と一致しない" }
        if (grayscale) require(decoded.colorModel.numColorComponents == 1) { "${label}はグレースケールPNGでなければならない" }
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

    private fun jobDirectory(jobId: JobId) = jobsDirectory.resolve(jobId.value.toString())
    private fun inputAssetsDirectory(jobId: JobId) = jobDirectory(jobId).resolve(INPUT_ASSETS_DIRECTORY)

    private data class AssetReferences(val assetId: String)
    private data class PersistedJobInputAssets(val schemaVersion: Int, val assetId: String, val width: Int, val height: Int)

    private companion object {
        const val INPUT_ASSETS_DIRECTORY = "input-assets"
        const val ORIGINAL_FILE = "original.bin"
        const val ORIENTED_IMAGE_FILE = "oriented-image.png"
        const val CONFIRMED_MASK_FILE = "confirmed-mask.png"
        const val RECORD_FILE = "assets.json"
        const val SCHEMA_VERSION = 1
        val UUID_TEXT = Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
        val PNG_SIGNATURE = byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)
    }
}
