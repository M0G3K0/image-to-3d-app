package dev.template.app.job

/** 入力画像に付ける、生成には使わない記録用の自由記述。 */
object InputImageAnnotation {
    const val MAX_CODE_POINTS = 500

    /** 空白だけなら説明なしに正規化し、それ以外は入力文字列をそのまま保つ。 */
    fun normalize(value: String?): String? {
        if (value == null) return null
        require(value.codePointCount(0, value.length) <= MAX_CODE_POINTS) {
            "入力画像の説明は${MAX_CODE_POINTS}文字以内でなければならない"
        }
        return value.takeUnless(String::isBlank)
    }
}
