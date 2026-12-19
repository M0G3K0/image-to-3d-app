package dev.template.app.job

import java.util.UUID

/** 確定前の入力編集単位を識別するUUID。 */
@JvmInline
value class DraftId(val value: UUID)

/** 画像取り込みで保存する元ファイルと、向き補正後の画素をPNGにした入力。 */
class DraftImageImport(
    originalFile: ByteArray,
    orientedImagePng: ByteArray,
    val width: Int,
    val height: Int
) {
    private val originalSnapshot = originalFile.copyOf()
    private val orientedPngSnapshot = orientedImagePng.copyOf()

    val originalFile: ByteArray get() = originalSnapshot.copyOf()
    val orientedImagePng: ByteArray get() = orientedPngSnapshot.copyOf()

    init {
        require(originalSnapshot.isNotEmpty()) { "元画像ファイルを空にできない" }
        require(orientedPngSnapshot.isNotEmpty()) { "向き補正後の画像を空にできない" }
        require(width > 0 && height > 0) { "向き補正後の画像寸法は1以上でなければならない" }
    }
}

/** ジョブが所有する画像・確定マスクの実体。配列は呼び出し側と共有しない。 */
class JobInputAssets(
    originalFile: ByteArray,
    orientedImagePng: ByteArray,
    confirmedMaskPng: ByteArray,
    val width: Int,
    val height: Int
) {
    private val originalSnapshot = originalFile.copyOf()
    private val orientedPngSnapshot = orientedImagePng.copyOf()
    private val confirmedMaskSnapshot = confirmedMaskPng.copyOf()

    val originalFile: ByteArray get() = originalSnapshot.copyOf()
    val orientedImagePng: ByteArray get() = orientedPngSnapshot.copyOf()
    val confirmedMaskPng: ByteArray get() = confirmedMaskSnapshot.copyOf()

    init {
        require(originalSnapshot.isNotEmpty()) { "元画像ファイルを空にできない" }
        require(orientedPngSnapshot.isNotEmpty()) { "向き補正後の画像を空にできない" }
        require(confirmedMaskSnapshot.isNotEmpty()) { "確定マスクを空にできない" }
        require(width > 0 && height > 0) { "向き補正後の画像寸法は1以上でなければならない" }
    }
}

/** 下書きの画像と、コピー元にある場合は確定マスクへの参照を表す。 */
data class DraftRecord(
    val id: DraftId,
    val image: ImageReference,
    val confirmedMask: ConfirmedMaskReference?,
    val width: Int,
    val height: Int,
    val confirmedJobId: JobId? = null,
    val pendingJobId: JobId? = null,
    val annotation: String? = null
)

/** 向き補正後の座標を持つ下書き入力画像。 */
class DraftInputImage(png: ByteArray, val width: Int, val height: Int) {
    private val imageSnapshot = png.copyOf()
    val png: ByteArray get() = imageSnapshot.copyOf()

    init {
        require(imageSnapshot.isNotEmpty()) { "下書き画像を空にできない" }
        require(width > 0 && height > 0) { "下書き画像の寸法は1以上でなければならない" }
    }
}

/** 下書きからジョブへ複製する画像実体。呼び出し側との配列共有を避ける。 */
class DraftInputAssets(
    originalFile: ByteArray,
    orientedImagePng: ByteArray,
    val width: Int,
    val height: Int
) {
    private val originalSnapshot = originalFile.copyOf()
    private val orientedSnapshot = orientedImagePng.copyOf()
    val originalFile: ByteArray get() = originalSnapshot.copyOf()
    val orientedImagePng: ByteArray get() = orientedSnapshot.copyOf()

    init {
        require(originalSnapshot.isNotEmpty()) { "元画像ファイルを空にできない" }
        require(orientedSnapshot.isNotEmpty()) { "向き補正後の画像を空にできない" }
        require(width > 0 && height > 0) { "画像寸法は1以上でなければならない" }
    }
}

/** 下書きの作成と画像取得を提供する保存境界。 */
interface DraftRepository {
    /** 元ファイルと向き補正後の画像を独立した下書きとして保存する。 */
    fun createFromImage(image: DraftImageImport): DraftRecord

    /** 確定済みジョブの画像と確定マスクの実体を複製して下書きを作る。 */
    fun createFromJob(jobId: JobId): DraftRecord

    /** 下書きIDで向き補正後の入力画像を返す。下書きがなければnull。 */
    fun readInputImage(draftId: DraftId): DraftInputImage?

    /** 確定登録のために、ジョブへ独立コピーする元ファイルと向き補正後画像を返す。 */
    fun readInputAssets(draftId: DraftId): DraftInputAssets?

    /** コピー元にあった確定マスクの実体を返す。なければnull。 */
    fun readConfirmedMask(draftId: DraftId): ByteArray?

    /** 下書きIDで記録を返す。下書きがなければnull。 */
    fun findById(draftId: DraftId): DraftRecord?

    /** 下書きの説明を保存する。空白だけの値は説明なしとして保存する。 */
    fun updateAnnotation(draftId: DraftId, annotation: String?): DraftRecord

    /** 最後に開いた下書き。アプリ再起動後の復元にも使う。 */
    fun currentDraftId(): DraftId?

    /** 確定済みジョブIDを返す。確定済み下書きの削除レシートも含む。 */
    fun findConfirmedJobId(draftId: DraftId): JobId?

    /** 確定前の試行IDを下書きへ保存し、再試行でも同じIDを返す。 */
    fun reserveConfirmationJobId(draftId: DraftId, proposedJobId: JobId): JobId

    /** ジョブ入力の保存後に、確定済みジョブIDを下書き記録へ原子的に記録する。 */
    fun recordConfirmedJobId(draftId: DraftId, jobId: JobId)

    /** 下書き本体を削除する前に削除レシートを永続化し、失敗時の再試行を可能にする。 */
    fun deleteConfirmedDraft(draftId: DraftId, jobId: JobId)

    /** 確定登録が成功した下書きと、その編集中状態を削除する。 */
    fun delete(draftId: DraftId)
}

/** ジョブの入力実体を保存し、所有ジョブ内の実体だけを下書きへ渡す境界。 */
interface JobInputAssetRepository {
    /** 登録済みジョブに入力実体を保存し、ジョブ記録の参照を更新する。 */
    fun storeForJob(jobId: JobId, assets: JobInputAssets): JobRecord

    /** ジョブ記録が参照する同じ所有ジョブの入力実体を返す。 */
    fun findByJobId(jobId: JobId): JobInputAssets?
}
