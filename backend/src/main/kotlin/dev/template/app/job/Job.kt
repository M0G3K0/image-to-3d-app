package dev.template.app.job

import java.time.Instant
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
 * @property annotation 入力画像の記録用注記。表示・読み戻しだけに使い、生成処理へ渡さない。
 */
data class JobInput(
    val image: ImageReference,
    val confirmedMask: ConfirmedMaskReference,
    val annotation: String?
)

/** ジョブに記録し、後続実行が参照する入力スナップショット。
 * @property image 実行開始時に選ばれた元画像の参照。
 * @property confirmedMask 実行開始時に選ばれた確定マスクの版参照。
 * @property annotation 入力とともに固定される記録用注記。ワーカー要求の入力には含めない。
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
            annotation = InputImageAnnotation.normalize(input.annotation)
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

/** 画面一覧用の永続ジョブ記録。日時なしの旧記録はnullのまま扱い、作成時刻を推測しない。 */
data class JobListEntry(
    val jobId: JobId,
    val job: JobRecord?,
    val createdAt: Instant?
)

/** 保存済みジョブを、作成日時の新しい順・同日時はジョブID昇順。日時不明の記録は末尾で返す読取境界。 */
fun interface JobListRepository {
    fun findAll(): List<JobListEntry>
}

/** 一つのジョブが所有するアプリ管理データを不可逆に削除する境界。 */
fun interface JobDeletionRepository {
    /** 対象ジョブが存在し管理記録を読める場合に、そのジョブフォルダだけを削除してtrueを返す。 */
    fun deleteJobData(jobId: JobId): Boolean
}

/** ジョブ内で現在選択している成功版を取得・更新する境界。版の内容は変更しない。 */
interface CurrentVersionRepository {
    /** 選択記録を復元できない場合は、登録順が最も新しい版を返す。版がなければnullを返す。 */
    fun findCurrentVersionByJobId(jobId: JobId): ResultId?

    /** 同じジョブに登録済みの版を選び、現在位置を保存する。保存失敗は呼び出し元へ伝える。 */
    fun selectCurrentVersion(jobId: JobId, versionId: ResultId)
}
