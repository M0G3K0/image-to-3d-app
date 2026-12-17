package dev.template.app.job

/** 同じジョブの保存・結果確定・削除を一つの排他区間で実行する境界。 */
interface JobWriteCoordinator {
    fun <T> withJobWriteLock(jobId: JobId, action: () -> T): T
}

/** インメモリの代役を使うテスト向け。永続化アダプターでは実ロックを渡す。 */
object NoOpJobWriteCoordinator : JobWriteCoordinator {
    override fun <T> withJobWriteLock(jobId: JobId, action: () -> T): T = action()
}
