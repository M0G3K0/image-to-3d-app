package dev.template.app.job

/** 版履歴の移動結果。移動できない理由を呼び出し側が区別できる。 */
sealed interface MeshVersionMoveResult {
    /** 現在版を移動した。 */
    data class Moved(val versionId: ResultId) : MeshVersionMoveResult

    /** 現在版がない。 */
    data object NoCurrentVersion : MeshVersionMoveResult

    /** 現在版に編集操作の親がないためundoできない。 */
    data object NoUndoCandidate : MeshVersionMoveResult

    /** redo候補がない。 */
    data object NoRedoCandidate : MeshVersionMoveResult

    /** 現在版がredo候補の親ではない。候補は保持する。 */
    data object CurrentVersionDoesNotMatchRedoParent : MeshVersionMoveResult
}

/**
 * メッシュ版のundo/redo位置を管理する。redo候補はメモリ上だけに置き、永続化しない。
 * 履歴選択と既存版を入力にする編集開始では候補を破棄し、裏の実行完了では変更しない。
 */
class MeshVersionUndoRedo(
    private val versions: CurrentVersionRepository,
    private val results: JobExecutionRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator
) {
    private val redoCandidatesByJob = mutableMapOf<JobId, ArrayDeque<RedoCandidate>>()

    /** 現在の編集版の親へ戻り、「親・子」の組をredo候補へ積む。根の版は移動しない。 */
    fun undo(jobId: JobId): MeshVersionMoveResult = writes.withJobWriteLock(jobId) {
        val currentId = versions.findCurrentVersionByJobId(jobId)
            ?: return@withJobWriteLock MeshVersionMoveResult.NoCurrentVersion
        val current = results.findAvailableResultsByJobId(jobId).firstOrNull { it.id == currentId }
            ?: return@withJobWriteLock MeshVersionMoveResult.NoCurrentVersion
        val parentId = current.inputVersionId ?: return@withJobWriteLock MeshVersionMoveResult.NoUndoCandidate

        versions.selectCurrentVersion(jobId, parentId)
        redoCandidatesByJob.getOrPut(jobId) { ArrayDeque() }.addLast(RedoCandidate(parentId, currentId))
        MeshVersionMoveResult.Moved(parentId)
    }

    /** 候補の親が現在版と一致するときだけ子へ進む。一致しない候補は利用者操作まで保持する。 */
    fun redo(jobId: JobId): MeshVersionMoveResult = writes.withJobWriteLock(jobId) {
        val candidates = redoCandidatesByJob[jobId]
            ?: return@withJobWriteLock MeshVersionMoveResult.NoRedoCandidate
        val candidate = candidates.lastOrNull()
            ?: return@withJobWriteLock MeshVersionMoveResult.NoRedoCandidate
        val currentId = versions.findCurrentVersionByJobId(jobId)
            ?: return@withJobWriteLock MeshVersionMoveResult.NoCurrentVersion
        if (currentId != candidate.parentVersionId) {
            return@withJobWriteLock MeshVersionMoveResult.CurrentVersionDoesNotMatchRedoParent
        }

        versions.selectCurrentVersion(jobId, candidate.childVersionId)
        candidates.removeLast()
        if (candidates.isEmpty()) redoCandidatesByJob.remove(jobId)
        MeshVersionMoveResult.Moved(candidate.childVersionId)
    }

    /** 履歴選択の保存成功後、同じジョブの書き込み排他区間内で呼び出す。 */
    internal fun clearAfterHistorySelectionUnderWriteLock(jobId: JobId) {
        redoCandidatesByJob.remove(jobId)
    }

    /** 編集実行の開始記録を保存した後、同じジョブの書き込み排他区間内で呼び出す。 */
    internal fun clearAfterEditingStartedUnderWriteLock(jobId: JobId) {
        redoCandidatesByJob.remove(jobId)
    }

    private data class RedoCandidate(val parentVersionId: ResultId, val childVersionId: ResultId)
}
