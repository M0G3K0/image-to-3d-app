package dev.template.app.worker

import java.time.Duration
import java.util.concurrent.TimeUnit

/** 停止を確認できたか、結果を確定できないかを表す。 */
enum class WorkerStopResult {
    STOPPED,
    CONFIRMATION_UNKNOWN
}

/** 終了要求を出しても、所有するワーカーの停止を確認できなかった。 */
class WorkerStopUnconfirmedException : IllegalStateException("ワーカーの停止を確認できない")

/**
 * ProcessBuilderから得た同一のProcessハンドルだけを操作し、停止確認を返す。
 * PIDや待ち受けポートから別プロセスを特定して終了させない。
 */
internal class WorkerProcessStopper(
    private val process: Process,
    private val requestCooperativeStop: () -> Unit,
    private val gracefulWait: Duration,
    private val terminationWait: Duration,
    private val forceWait: Duration
) {
    init {
        require(!gracefulWait.isNegative && !gracefulWait.isZero)
        require(!terminationWait.isNegative && !terminationWait.isZero)
        require(!forceWait.isNegative && !forceWait.isZero)
    }

    fun stop(): WorkerStopResult {
        var interrupted = false

        fun isStopped(): Boolean = runCatching { !process.isAlive }.getOrDefault(false)
        fun waitForStop(timeout: Duration): Boolean = try {
            process.waitFor(timeout.toMillis(), TimeUnit.MILLISECONDS) || isStopped()
        } catch (_: InterruptedException) {
            interrupted = true
            false
        } catch (_: Exception) {
            false
        }

        try {
            if (isStopped()) return WorkerStopResult.STOPPED

            // A worker acknowledgement begins shutdown; it is not itself proof of exit.
            runCatching(requestCooperativeStop)
            if (waitForStop(gracefulWait)) return WorkerStopResult.STOPPED

            // The Process handle came directly from this manager's ProcessBuilder.start().
            runCatching { process.destroy() }
            if (waitForStop(terminationWait)) return WorkerStopResult.STOPPED

            runCatching { process.destroyForcibly() }
            if (waitForStop(forceWait)) return WorkerStopResult.STOPPED

            return WorkerStopResult.CONFIRMATION_UNKNOWN
        } finally {
            if (interrupted) Thread.currentThread().interrupt()
        }
    }
}
