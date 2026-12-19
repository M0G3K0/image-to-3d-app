package dev.template.app.preprocessing

import dev.template.app.job.JobId
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobRepository
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.StoredGeneratedInput
import java.io.ByteArrayInputStream
import java.io.IOException
import javax.imageio.ImageIO

/** 保存済みジョブ入力から生成用PNGを準備し、同じジョブに登録して読み戻す。 */
class PrepareStoredJobGenerationInput(
    private val jobs: JobRepository,
    private val assets: JobInputAssetRepository,
    private val prepare: PrepareGeneratedInput,
    private val store: FileSystemJobStore
) {
    fun execute(jobId: JobId): StoredGeneratedInput {
        val job = jobs.findById(jobId) ?: throw NoSuchElementException("ジョブが見つからない")
        val stored = assets.findByJobId(jobId) ?: throw IOException("確定入力の実体がない")
        val oriented = decodePng(stored.orientedImagePng, "向き補正済み画像")
        val mask = decodePng(stored.confirmedMaskPng, "確定マスク")
        require(oriented.width == stored.width && oriented.height == stored.height) {
            "向き補正済み画像の寸法が保存記録と一致しない"
        }
        require(mask.width == stored.width && mask.height == stored.height) {
            "確定マスクの寸法が保存記録と一致しない"
        }

        val pixels = try {
            Math.multiplyExact(stored.width, stored.height)
        } catch (overflow: ArithmeticException) {
            throw IllegalArgumentException("確定入力の画素数が扱える範囲を超えている", overflow)
        }
        val rgb = ByteArray(Math.multiplyExact(pixels, 3))
        val alpha = ByteArray(pixels)
        val coverage = DoubleArray(pixels)
        for (y in 0 until stored.height) {
            for (x in 0 until stored.width) {
                val index = y * stored.width + x
                val argb = oriented.getRGB(x, y)
                rgb[index * 3] = ((argb ushr 16) and 0xff).toByte()
                rgb[index * 3 + 1] = ((argb ushr 8) and 0xff).toByte()
                rgb[index * 3 + 2] = (argb and 0xff).toByte()
                alpha[index] = ((argb ushr 24) and 0xff).toByte()
                coverage[index] = mask.raster.getSample(x, y, 0) / 255.0
            }
        }
        val image = OrientedRgbImage(job.input.image, stored.width, stored.height, rgb, alpha)
        val confirmedMask = ConfirmedMaskCoverage(job.input.confirmedMask, stored.width, stored.height, coverage)
        val id = prepare.prepare(jobId, image, confirmedMask)
        return store.findGeneratedInput(jobId, id) ?: throw IOException("生成用画像を保存後に読み戻せない")
    }

    private fun decodePng(bytes: ByteArray, label: String) =
        try {
            ImageIO.read(ByteArrayInputStream(bytes)) ?: throw IOException("${label}をPNGとして読めない")
        } catch (failure: IOException) {
            throw failure
        } catch (failure: Exception) {
            throw IOException("${label}をPNGとして読めない", failure)
        }
}
