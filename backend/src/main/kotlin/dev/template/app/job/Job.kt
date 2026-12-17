package dev.template.app.job

import java.util.UUID

/** 画像入力の安定した参照。元画像の保存方法と識別子の発行は入力・保存側の契約が担う。 */
@JvmInline
value class ImageReference(val value: String) {
    init {
        require(value.isNotBlank()) { "画像の参照は空にできない" }
    }
}

/** 確定済みマスクの不変な版への参照。編集中のマスクそのものは保持しない。 */
@JvmInline
value class ConfirmedMaskReference(val value: String) {
    init {
        require(value.isNotBlank()) { "確定マスクの参照は空にできない" }
    }
}

/** ジョブを識別する値。 */
@JvmInline
value class JobId(val value: UUID)

/** 実行開始時に選ばれた入力。すべて不変値または不変版への参照で構成する。 */
data class JobInput(
    val image: ImageReference,
    val confirmedMask: ConfirmedMaskReference,
    val annotation: String?
)

/** ジョブに記録し、後続実行が参照する入力スナップショット。 */
data class JobInputSnapshot private constructor(
    val image: ImageReference,
    val confirmedMask: ConfirmedMaskReference,
    val annotation: String?
) {
    companion object {
        /** 呼び出し時点の選択値だけを取り込み、編集中のオブジェクトを保持しない。 */
        fun capture(input: JobInput): JobInputSnapshot = JobInputSnapshot(
            image = input.image,
            confirmedMask = input.confirmedMask,
            annotation = input.annotation
        )
    }
}

/** 処理状態を持たず、入力スナップショットを保持するジョブ記録。 */
data class JobRecord(
    val id: JobId,
    val input: JobInputSnapshot
)

/** ジョブ記録の保存境界。ファイル保存の実装は保存・履歴の作業で行う。 */
interface JobRepository {
    fun save(job: JobRecord)

    fun findById(id: JobId): JobRecord?
}
