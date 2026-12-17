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

/** ジョブを識別する値。
 * @property value ジョブ記録を一意に識別するUUID。
 */
@JvmInline
value class JobId(val value: UUID)

/** 実行開始時に選ばれた入力。
 * @property image 元画像の安定した参照。
 * @property confirmedMask 編集中ではなく、確定済みマスクの版への参照。
 * @property annotation 入力とともに使う任意の注記。
 */
data class JobInput(
    val image: ImageReference,
    val confirmedMask: ConfirmedMaskReference,
    val annotation: String?
)

/** ジョブに記録し、後続実行が参照する入力スナップショット。
 * @property image 実行開始時に選ばれた元画像の参照。
 * @property confirmedMask 実行開始時に選ばれた確定マスクの版参照。
 * @property annotation 実行開始時に選ばれた注記。
 */
data class JobInputSnapshot(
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

/** 処理状態を持たず、入力スナップショットを保持するジョブ記録。
 * @property id 記録を参照するジョブ識別子。
 * @property input 実行開始時点に固定された入力。
 */
data class JobRecord(
    val id: JobId,
    val input: JobInputSnapshot
)

/** ジョブ記録の保存境界。ファイル保存の実装は保存・履歴の作業で行う。 */
interface JobRepository {
    /** ジョブ記録を保存する。保存失敗は呼び出し元へ伝える。 */
    fun save(job: JobRecord)

    /** 識別子でジョブ記録を取得する。未登録ならnullを返す。 */
    fun findById(id: JobId): JobRecord?
}
