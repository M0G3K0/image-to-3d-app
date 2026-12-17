package dev.template.app.worker

import java.nio.file.Path
import java.security.SecureRandom
import java.time.Duration
import java.util.HexFormat
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** 自分で起動したプロセスの接続先を検証し、失敗時はそのプロセスを終了する。 */
class WorkerProcess private constructor(
    val port: Int,
    private val process: Process,
    val executions: WorkerExecutionClient
) : AutoCloseable {
    private val stopper = WorkerProcessStopper(
        process = process,
        requestCooperativeStop = { executions.requestShutdown(); Unit },
        gracefulWait = STOP_WAIT,
        terminationWait = STOP_WAIT,
        forceWait = STOP_WAIT
    )

    /** 停止要求を送り、起動時に所有確認したProcessハンドルで終了を確認する。 */
    fun stop(): WorkerStopResult = stopper.stop()

    override fun close() {
        val result = try {
            stop()
        } finally {
            executions.close()
        }
        if (result == WorkerStopResult.CONFIRMATION_UNKNOWN) throw WorkerStopUnconfirmedException()
    }

    companion object {
        private val STOP_WAIT = Duration.ofSeconds(3)

        private fun workerStartupFailureMessage(line: String?): String = when (line) {
            "STARTUP_FAILED worker_port_in_use" -> "ワーカー用ポートはすでに使用されています"
            "STARTUP_FAILED worker_bind_failed" -> "ワーカーがループバックポートを開けませんでした"
            "STARTUP_FAILED invalid_worker_configuration" -> "ワーカーの起動設定が不正です"
            else -> "ワーカーが起動ポートを返しませんでした"
        }

        fun start(directory: Path, python: String = "python3", requestedPort: Int = 0): WorkerProcess {
            require(requestedPort in 0..65535) { "Invalid requested worker port" }
            val secret = ByteArray(32).also { SecureRandom().nextBytes(it) }
            val builder = ProcessBuilder(python, "-m", "worker.server")
                .directory(directory.toFile())
                .redirectError(ProcessBuilder.Redirect.DISCARD)
            builder.environment()["APP_WORKER_PORT"] = requestedPort.toString()
            val process = builder.start()
            val reader = Executors.newSingleThreadExecutor()
            try {
                process.outputStream.bufferedWriter().use {
                    it.write(HexFormat.of().formatHex(secret))
                    it.newLine()
                }
                val startupLine = reader.submit<String?> { process.inputStream.bufferedReader().readLine() }
                    .get(5, TimeUnit.SECONDS)
                val port = startupLine?.toIntOrNull()
                    ?: throw WorkerConnectionException(workerStartupFailureMessage(startupLine))
                WorkerConnection(secret).verify(port)
                return WorkerProcess(port, process, WorkerExecutionClient(port, secret))
            } catch (e: Exception) {
                val cleanup = WorkerProcessStopper(
                    process = process,
                    requestCooperativeStop = {},
                    gracefulWait = Duration.ofMillis(1),
                    terminationWait = STOP_WAIT,
                    forceWait = STOP_WAIT
                ).stop()
                if (cleanup == WorkerStopResult.CONFIRMATION_UNKNOWN) {
                    e.addSuppressed(WorkerStopUnconfirmedException())
                }
                if (e is InterruptedException) Thread.currentThread().interrupt()
                throw WorkerConnectionException("Worker startup verification failed", e)
            } finally {
                reader.shutdownNow()
                secret.fill(0)
            }
        }
    }
}
