package dev.template.app.preprocessing

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.storage.CropRectangle
import dev.template.app.storage.GeneratedInputConditions
import dev.template.app.storage.NormalizedRgb
import java.awt.image.BufferedImage
import java.io.ByteArrayOutputStream
import java.io.IOException
import javax.imageio.ImageIO
import kotlin.math.floor

private const val RGB_CHANNELS = 3

private fun checkedPixelCount(width: Int, height: Int): Int {
    require(width > 0 && height > 0) { "画像の幅と高さは1以上でなければならない" }
    return try {
        Math.multiplyExact(width, height)
    } catch (overflow: ArithmeticException) {
        throw IllegalArgumentException("画像の画素数が扱える範囲を超えている", overflow)
    }
}

/**
 * 参照解決済みで、向き補正後の座標に並ぶ画像入力。
 *
 * @property reference 元画像の保存参照。
 * @property width 画像の幅。単位は画素。
 * @property height 画像の高さ。単位は画素。
 * @property rgb 行優先でRGB順に並べた8bit各色の画素列。
 * @property alpha 行優先の8bitアルファ列。nullの場合は全画素を不透明として扱う。
 */
class OrientedRgbImage(
    val reference: ImageReference,
    val width: Int,
    val height: Int,
    val rgb: ByteArray,
    val alpha: ByteArray? = null
) {
    init {
        val pixels = checkedPixelCount(width, height)
        val requiredRgbSize = try {
            Math.multiplyExact(pixels, RGB_CHANNELS)
        } catch (overflow: ArithmeticException) {
            throw IllegalArgumentException("RGB画素数が扱える範囲を超えている", overflow)
        }
        require(rgb.size == requiredRgbSize) { "RGB画素数が画像寸法と一致しない" }
        require(alpha == null || alpha.size == pixels) { "アルファ画素数が画像寸法と一致しない" }
    }
}

/**
 * 確定マスクの論理的な被覆率。
 *
 * @property reference 確定マスクの保存参照。
 * @property width マスクの幅。画像と同じ画素座標を使う。
 * @property height マスクの高さ。画像と同じ画素座標を使う。
 * @property values 行優先の被覆率。各値は0以上1以下で、0は対象外、1は完全な被覆を表す。
 */
class ConfirmedMaskCoverage(
    val reference: ConfirmedMaskReference,
    val width: Int,
    val height: Int,
    val values: DoubleArray
) {
    init {
        val pixels = checkedPixelCount(width, height)
        require(values.size == pixels) { "マスク被覆数が画像寸法と一致しない" }
        require(values.all { it.isFinite() && it in 0.0..1.0 }) { "マスク被覆率は有限の0から1でなければならない" }
    }
}

/**
 * 変換コアが作り、保存境界へ渡す生成用PNGと変換条件。
 *
 * @property png PNG形式の正方形生成用画像。
 * @property conditions 再現に必要な入力参照と変換条件。
 */
data class PreparedGeneratedImage(
    val png: ByteArray,
    val conditions: GeneratedInputConditions
)

class EmptyConfirmedMaskException : IllegalArgumentException("確定マスクが空のため生成用画像を作れない")

/**
 * 参照解決や画像読込を行わず、向き補正済み画素と確定マスクだけから生成用PNGを作る。
 *
 * 空マスク、寸法不一致、不正な画素配列は入力エラーとして拒否する。
 * 元画像とマスクの配列は変更しない。
 */
class MaskToGeneratedImageTransformer {
    fun transform(image: OrientedRgbImage, mask: ConfirmedMaskCoverage): PreparedGeneratedImage {
        require(image.width == mask.width && image.height == mask.height) {
            "画像と確定マスクの寸法が一致しない"
        }

        val bounds = findBounds(image.width, image.height, mask.values)
        val cropWidth = bounds.right - bounds.left + 1
        val cropHeight = bounds.bottom - bounds.top + 1
        val longestSide = maxOf(cropWidth, cropHeight)
        val outputSide = floor(longestSide / FOREGROUND_RATIO).toInt()
        check(outputSide >= cropWidth && outputSide >= cropHeight) { "正方形PNGの寸法を計算できない" }
        val leftOffset = Math.floorDiv(outputSide - cropWidth, 2)
        val topOffset = Math.floorDiv(outputSide - cropHeight, 2)
        val output = BufferedImage(outputSide, outputSide, BufferedImage.TYPE_INT_RGB)
        fillBackground(output)

        for (sourceY in bounds.top..bounds.bottom) {
            for (sourceX in bounds.left..bounds.right) {
                val sourcePixel = sourceY * image.width + sourceX
                val coverage = mask.values[sourcePixel]
                val sourceAlpha = image.alpha?.get(sourcePixel)?.toUnsignedInt()?.div(255.0) ?: 1.0
                val effectiveAlpha = sourceAlpha * coverage
                val sourceChannel = sourcePixel * RGB_CHANNELS
                val red = composite(image.rgb[sourceChannel].toUnsignedInt(), effectiveAlpha)
                val green = composite(image.rgb[sourceChannel + 1].toUnsignedInt(), effectiveAlpha)
                val blue = composite(image.rgb[sourceChannel + 2].toUnsignedInt(), effectiveAlpha)
                val targetX = leftOffset + sourceX - bounds.left
                val targetY = topOffset + sourceY - bounds.top
                output.setRGB(targetX, targetY, (red shl 16) or (green shl 8) or blue)
            }
        }

        val png = ByteArrayOutputStream().use { encoded ->
            if (!ImageIO.write(output, PNG_FORMAT, encoded)) throw IOException("PNGエンコーダーが利用できない")
            encoded.toByteArray()
        }
        return PreparedGeneratedImage(
            png = png,
            conditions = GeneratedInputConditions(
                sourceImage = image.reference,
                confirmedMask = mask.reference,
                cropRectangle = CropRectangle(bounds.left, bounds.top, bounds.right, bounds.bottom),
                outputWidth = outputSide,
                outputHeight = outputSide,
                transformContractVersion = TRANSFORM_CONTRACT_VERSION,
                backgroundRgb = NormalizedRgb(BACKGROUND, BACKGROUND, BACKGROUND),
                foregroundRatio = FOREGROUND_RATIO,
                alphaCompositingRule = ALPHA_COMPOSITING_RULE
            )
        )
    }

    private fun findBounds(width: Int, height: Int, values: DoubleArray): Bounds {
        var left = width
        var top = height
        var right = -1
        var bottom = -1
        for (y in 0 until height) {
            for (x in 0 until width) {
                if (values[y * width + x] > 0.0) {
                    left = minOf(left, x)
                    top = minOf(top, y)
                    right = maxOf(right, x)
                    bottom = maxOf(bottom, y)
                }
            }
        }
        if (right < left || bottom < top) throw EmptyConfirmedMaskException()
        return Bounds(left, top, right, bottom)
    }

    private fun fillBackground(image: BufferedImage) {
        val gray = backgroundChannel()
        val rgb = (gray shl 16) or (gray shl 8) or gray
        for (y in 0 until image.height) {
            for (x in 0 until image.width) image.setRGB(x, y, rgb)
        }
    }

    private fun backgroundChannel() = (BACKGROUND * BYTE_MAX).toInt()

    private fun composite(sourceChannel: Int, alpha: Double): Int =
        (sourceChannel * alpha + BYTE_BACKGROUND * (1.0 - alpha)).toInt()

    private fun Byte.toUnsignedInt() = toInt() and 0xff

    private data class Bounds(val left: Int, val top: Int, val right: Int, val bottom: Int)

    private companion object {
        const val BYTE_MAX = 255.0
        const val BYTE_BACKGROUND = BYTE_MAX * BACKGROUND
        const val BACKGROUND = 0.5
        const val FOREGROUND_RATIO = 0.85
        const val PNG_FORMAT = "png"
        const val TRANSFORM_CONTRACT_VERSION = "mask-image-v1"
        const val ALPHA_COMPOSITING_RULE =
            "alpha=sourceAlpha*maskCoverage;rgb=sourceRgb*alpha+0.5*(1-alpha);uint8=truncate"

    }
}
