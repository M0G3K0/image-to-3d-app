package dev.template.app.job

/** 同じ下書きの入力資産と編集状態の書き込みを直列化する境界。 */
interface DraftWriteCoordinator {
    fun <T> withDraftWriteLock(draftId: DraftId, action: () -> T): T
}

/** インメモリの代役を使うテスト向け。永続化アダプターでは実ロックを渡す。 */
object NoOpDraftWriteCoordinator : DraftWriteCoordinator {
    override fun <T> withDraftWriteLock(draftId: DraftId, action: () -> T): T = action()
}
