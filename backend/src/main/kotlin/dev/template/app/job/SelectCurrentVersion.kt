package dev.template.app.job

/** 履歴から現在位置を移す。undo対象にはせず、redo候補を破棄する。 */
class SelectCurrentVersion(
    private val versions: CurrentVersionRepository,
    private val undoRedo: MeshVersionUndoRedo? = null,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator
) {
    /** 指定したジョブ内の登録済み版を現在位置にする。保存失敗時はredo候補も保持する。 */
    fun execute(jobId: JobId, versionId: ResultId) = writes.withJobWriteLock(jobId) {
        versions.selectCurrentVersion(jobId, versionId)
        undoRedo?.clearAfterHistorySelectionUnderWriteLock(jobId)
    }
}
