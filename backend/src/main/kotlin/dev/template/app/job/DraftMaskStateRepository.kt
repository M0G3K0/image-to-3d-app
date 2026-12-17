package dev.template.app.job

/** ジョブの未確定マスク状態を復元した結果。 */
sealed interface DraftMaskStateRestoreResult {
    /**
     * 最後に保存できたバイト列。保存後の編集が失われた可能性も含む。
     * 返すバイト列は複製であり、呼び出し側が変更しても保存データは変わらない。
     */
    class Restored(bytes: ByteArray) : DraftMaskStateRestoreResult {
        private val savedBytes = bytes.copyOf()

        val bytes: ByteArray
            get() = savedBytes.copyOf()

        val unsavedEditsMayHaveBeenLost: Boolean = true
    }

    /** 保存状態はあるが読み取れない。保存層は修復・置換しない。 */
    data object Unrestorable : DraftMaskStateRestoreResult

    /** このジョブには未確定マスク状態が保存されていない。 */
    data object NoSavedState : DraftMaskStateRestoreResult
}

/** [JobRecord] の確定マスクとは別に、編集中のマスク状態を保存する境界。 */
interface DraftMaskStateRepository {
    /** 空でない形式不透明な状態を保存する。失敗時は前回保存状態を置き換えず、呼び出し側へ返す。 */
    fun saveDraftMaskState(jobId: JobId, bytes: ByteArray)

    /** 最後に保存された状態を復元する。読み取れない場合と保存がない場合は区別して返す。 */
    fun restoreDraftMaskState(jobId: JobId): DraftMaskStateRestoreResult
}
