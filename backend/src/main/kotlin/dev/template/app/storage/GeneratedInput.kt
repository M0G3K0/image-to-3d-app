package dev.template.app.storage

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import java.util.UUID

@JvmInline
value class GeneratedInputId(val value: UUID)

/** 向き補正後の画像座標で表し、右端・下端を含む切り出し矩形。 */
data class CropRectangle(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int
) {
    init {
        require(left >= 0 && top >= 0) { "切り出し位置は0以上でなければならない" }
        require(right >= left && bottom >= top) { "切り出し矩形の右端・下端は左端・上端以降でなければならない" }
    }
}

data class NormalizedRgb(val red: Double, val green: Double, val blue: Double) {
    init {
        require(listOf(red, green, blue).all { it.isFinite() && it in 0.0..1.0 }) {
            "背景色は0から1の正規化RGBでなければならない"
        }
    }
}

/** 派生画像の保存時にいっしょに保持する変換条件。 */
data class GeneratedInputConditions(
    val sourceImage: ImageReference,
    val confirmedMask: ConfirmedMaskReference,
    val cropRectangle: CropRectangle,
    val outputWidth: Int,
    val outputHeight: Int,
    val transformContractVersion: String,
    val backgroundRgb: NormalizedRgb,
    val foregroundRatio: Double,
    val alphaCompositingRule: String
) {
    init {
        require(outputWidth > 0 && outputHeight > 0 && outputWidth == outputHeight) {
            "生成用画像の出力寸法は正の正方形でなければならない"
        }
        require(transformContractVersion.isNotBlank()) { "変換契約版は空にできない" }
        require(foregroundRatio.isFinite() && foregroundRatio > 0.0) { "前景比率は正の有限値でなければならない" }
        require(alphaCompositingRule.isNotBlank()) { "透明度合成規則は空にできない" }
    }
}

data class StoredGeneratedInput(
    val id: GeneratedInputId,
    val jobId: JobId,
    val png: ByteArray,
    val conditions: GeneratedInputConditions
)

internal data class PersistedGeneratedInputRecord(
    val schemaVersion: Int,
    val generatedInputId: String,
    val jobId: String,
    val sourceImageReference: String,
    val confirmedMaskReference: String,
    val cropRectangle: CropRectangle,
    val outputWidth: Int,
    val outputHeight: Int,
    val transformContractVersion: String,
    val backgroundRgb: NormalizedRgb,
    val foregroundRatio: Double,
    val alphaCompositingRule: String,
    val generatedImageReference: String
)
