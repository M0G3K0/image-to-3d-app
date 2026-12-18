package dev.template.app.desktop

import dev.template.app.worker.WorkerStopResult
import dev.template.app.job.ExecutionId
import dev.template.app.worker.WorkerExecutionGateway
import dev.template.app.worker.WorkerExecutionRequest
import dev.template.app.worker.WorkerInquiry
import dev.template.app.worker.WorkerSubmission
import java.net.URI
import java.util.concurrent.atomic.AtomicBoolean

/** The worker process owned by this local application instance. */
interface OwnedWorker {
    val port: Int
    fun stop(): WorkerStopResult
    fun release()
    fun submitExecution(request: WorkerExecutionRequest): WorkerSubmission = WorkerSubmission.Rejected("worker_unavailable")
    fun inquireExecution(executionId: ExecutionId): WorkerInquiry = WorkerInquiry.Unavailable(executionId)
}

fun interface OwnedWorkerStarter {
    fun start(): OwnedWorker
}

data class LocalApplicationStatus(
    val state: String,
    val backendAddress: String,
    val workerAddress: String
)

enum class LocalApplicationStopResult {
    STOPPED,
    CONFIRMATION_UNKNOWN
}

/** Coordinates only the backend and worker started by this application instance. */
class DesktopAppLifecycle(private val workerStarter: OwnedWorkerStarter) : AutoCloseable, WorkerExecutionGateway {
    private val started = AtomicBoolean(false)
    private val stopAttempted = AtomicBoolean(false)
    @Volatile private var worker: OwnedWorker? = null
    @Volatile private var applicationStatus: LocalApplicationStatus? = null
    @Volatile private var stopResult: LocalApplicationStopResult? = null

    fun start(backendPort: Int): LocalApplicationStatus {
        require(backendPort in 1..65535)
        check(started.compareAndSet(false, true)) { "アプリは既に起動処理を開始している" }

        val ownedWorker = try {
            workerStarter.start()
        } catch (failure: Exception) {
            throw DesktopStartupException("ワーカーの起動または接続確認に失敗した", failure)
        }

        worker = ownedWorker
        return LocalApplicationStatus(
            state = "RUNNING",
            backendAddress = localAddress(backendPort),
            workerAddress = localAddress(ownedWorker.port)
        ).also { applicationStatus = it }
    }

    fun status(): LocalApplicationStatus? = applicationStatus

    override fun submit(request: WorkerExecutionRequest): WorkerSubmission =
        worker?.submitExecution(request) ?: WorkerSubmission.Rejected("worker_unavailable")

    override fun inquire(executionId: ExecutionId): WorkerInquiry =
        worker?.inquireExecution(executionId) ?: WorkerInquiry.Unavailable(executionId)

    @Synchronized
    fun requestShutdown(): LocalApplicationStopResult {
        stopResult?.let { return it }
        val ownedWorker = worker ?: return LocalApplicationStopResult.CONFIRMATION_UNKNOWN.also { result ->
            applicationStatus = applicationStatus?.copy(state = result.toApplicationState())
        }
        if (!stopAttempted.compareAndSet(false, true)) {
            return stopResult ?: LocalApplicationStopResult.CONFIRMATION_UNKNOWN
        }

        val result = try {
            ownedWorker.stop()
        } catch (_: Exception) {
            WorkerStopResult.CONFIRMATION_UNKNOWN
        } finally {
            runCatching { ownedWorker.release() }
            worker = null
        }

        return (if (result == WorkerStopResult.STOPPED) {
            LocalApplicationStopResult.STOPPED
        } else {
            LocalApplicationStopResult.CONFIRMATION_UNKNOWN
        }).also {
            stopResult = it
            applicationStatus = applicationStatus?.copy(state = it.toApplicationState())
        }
    }

    override fun close() {
        if (worker != null && !stopAttempted.get()) requestShutdown()
    }

    private fun localAddress(port: Int) = URI("http", null, HOST, port, null, null, null).toString()

    private fun LocalApplicationStopResult.toApplicationState() = when (this) {
        LocalApplicationStopResult.STOPPED -> "STOPPED"
        LocalApplicationStopResult.CONFIRMATION_UNKNOWN -> "CONFIRMATION_UNKNOWN"
    }

    companion object {
        const val HOST = "127.0.0.1"
    }
}

class DesktopStartupException(message: String, cause: Throwable) : IllegalStateException(message, cause)
