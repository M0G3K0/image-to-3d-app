package dev.template.app.preprocessing

import java.io.ByteArrayInputStream
import javax.imageio.ImageIO

class EmptyDraftMaskException : IllegalArgumentException("確定マスクが空のため登録できない")

/** 編集状態APIで受け取るグレースケールPNGを、下書き画像との寸法・内容を含めて検証する。 */
object MaskPng {
    private val signature = byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)

    fun validate(bytes: ByteArray, width: Int, height: Int, rejectEmpty: Boolean = false) {
        require(bytes.size >= signature.size && bytes.copyOfRange(0, signature.size).contentEquals(signature)) {
            "マスクはPNGでなければならない"
        }
        val image = try {
            ImageIO.read(ByteArrayInputStream(bytes))
        } catch (failure: Exception) {
            throw IllegalArgumentException("マスクPNGを読み取れない", failure)
        } ?: throw IllegalArgumentException("マスクPNGを読み取れない")
        require(image.width == width && image.height == height) { "マスクの寸法が下書き画像と一致しない" }
        require(image.colorModel.numColorComponents == 1) { "マスクはグレースケールPNGでなければならない" }
        if (rejectEmpty) {
            for (y in 0 until height) {
                for (x in 0 until width) {
                    if (image.raster.getSample(x, y, 0) != 0) return
                }
            }
            throw EmptyDraftMaskException()
        }
    }
}
