package dev.template.app.worker

import com.sun.net.httpserver.HttpServer
import dev.template.app.job.ExecutionId
import dev.template.app.job.ProcessingKind
import java.net.InetSocketAddress
import java.nio.file.Path
import java.time.Duration
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import org.junit.jupiter.api.io.TempDir
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

class WorkerExecutionClientTest {
    @Test
    fun `秘密値をX-Worker-Tokenヘッダーだけで送信しURLへ含めない`(@TempDir directory: Path) {
        val secret = ByteArray(32) { (it + 1).toByte() }
        val token = java.util.HexFormat.of().formatHex(secret)
        val requests = CopyOnWriteArrayList<Pair<String, String?>>()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/executions") { exchange ->
            requests += exchange.requestURI.toString() to exchange.requestHeaders.getFirst("X-Worker-Token")
            if (exchange.requestMethod == "POST") {
                val id = UUID.nameUUIDFromBytes("worker-secret-header".toByteArray())
                val body = """{"executionId":"$id","status":"RUNNING","outputReferences":[],"outputFormatIdentifier":null,"appliedConditions":{},"failureReason":null}""".toByteArray()
                exchange.responseHeaders.add("Content-Type", "application/json")
                exchange.sendResponseHeaders(202, body.size.toLong())
                exchange.responseBody.use { it.write(body) }
            } else {
                exchange.sendResponseHeaders(404, -1)
                exchange.close()
            }
        }
        server.start()
        val id = ExecutionId(UUID.nameUUIDFromBytes("worker-secret-header".toByteArray()))
        val request = WorkerExecutionWorkspaces(directory).create(id, emptyMap()).request(ProcessingKind("generation"))
        val client = WorkerExecutionClient(server.address.port, secret)
        try {
            assertIs<WorkerInquiry.NotFound>(client.inquire(id))
            assertIs<WorkerSubmission.Accepted>(client.submit(request))
            assertEquals(2, requests.size)
            requests.forEach { (uri, suppliedToken) ->
                assertTrue(uri == "/executions" || uri == "/executions/${id.value}")
                assertEquals(token, suppliedToken)
                assertTrue(!uri.contains(token))
            }
        } finally {
            client.close()
            server.stop(0)
        }
    }

    @Test
    fun `Pythonワーカーが受付状態を実行IDで返す`(@TempDir directory: Path) {
        WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            val executionId = ExecutionId(UUID.randomUUID())
            val workspace = WorkerExecutionWorkspaces(directory)
                .create(executionId, emptyMap())
            val request = workspace.request(
                ProcessingKind("generation"),
                operationConditions = mapOf("quality" to "draft")
            )

            val submission = worker.executions.submit(request)
            val accepted = assertIs<WorkerSubmission.Accepted>(submission)
            assertEquals(executionId, accepted.execution.executionId)
            assertEquals(WorkerExecutionState.RUNNING, accepted.execution.state)

            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2)
            var inquiry: WorkerInquiry = worker.executions.inquire(executionId)
            while (inquiry is WorkerInquiry.Found && inquiry.execution.state == WorkerExecutionState.RUNNING && System.nanoTime() < deadline) {
                Thread.sleep(10)
                inquiry = worker.executions.inquire(executionId)
            }
            val found = assertIs<WorkerInquiry.Found>(inquiry)
            // 実処理のハンドラーは後続の生成実装で登録する。ここではその未登録状態が成功に化けないことを確かめる。
            assertEquals(WorkerExecutionState.FAILED, found.execution.state)
            assertIs<WorkerSubmission.AlreadyAttempted>(worker.executions.submit(request))
        }
    }

    @Test
    fun `再起動したワーカーは前の実行記録を引き継がない`(@TempDir directory: Path) {
        val executionId = ExecutionId(UUID.randomUUID())
        val workspace = WorkerExecutionWorkspaces(directory).create(executionId, emptyMap())
        val request = workspace.request(ProcessingKind("generation"))

        WorkerProcess.start(Path.of("..", "worker")).use { firstWorker ->
            assertIs<WorkerSubmission.Accepted>(firstWorker.executions.submit(request))
            assertIs<WorkerInquiry.Found>(firstWorker.executions.inquire(executionId))
            assertEquals(WorkerStopResult.STOPPED, firstWorker.stop())
        }

        WorkerProcess.start(Path.of("..", "worker")).use { restartedWorker ->
            assertIs<WorkerInquiry.NotFound>(restartedWorker.executions.inquire(executionId))
        }
    }

    @Test
    fun `受付応答が失われても同じIDを再照会しPOSTを再送しない`(@TempDir directory: Path) {
        val secret = ByteArray(32) { it.toByte() }
        val posts = AtomicInteger()
        val releasePost = CountDownLatch(1)
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val executor = Executors.newCachedThreadPool()
        server.executor = executor
        server.createContext("/executions") { exchange ->
            if (exchange.requestMethod == "POST") {
                posts.incrementAndGet()
                // Simulate a worker that accepted the request but never returned its HTTP response.
                releasePost.await(2, TimeUnit.SECONDS)
                runCatching { exchange.close() }
            } else if (exchange.requestMethod == "GET") {
                val body = """{"executionId":"${UUID.nameUUIDFromBytes("lost-ack".toByteArray())}","status":"RUNNING","outputReferences":[],"outputFormatIdentifier":null,"appliedConditions":{},"failureReason":null}""".toByteArray()
                exchange.responseHeaders.add("Content-Type", "application/json")
                exchange.sendResponseHeaders(200, body.size.toLong())
                exchange.responseBody.use { it.write(body) }
            } else {
                exchange.sendResponseHeaders(405, -1)
                exchange.close()
            }
        }
        server.start()
        val id = ExecutionId(UUID.nameUUIDFromBytes("lost-ack".toByteArray()))
        val workspace = WorkerExecutionWorkspaces(directory).create(id, emptyMap())
        val client = WorkerExecutionClient(server.address.port, secret, Duration.ofMillis(150))
        try {
            val request = workspace.request(ProcessingKind("generation"))
            assertIs<WorkerSubmission.AcceptanceUnknown>(client.submit(request))
            assertIs<WorkerInquiry.Found>(client.inquire(id))
            assertIs<WorkerSubmission.AlreadyAttempted>(client.submit(request))
            assertEquals(1, posts.get())
        } finally {
            releasePost.countDown()
            client.close()
            server.stop(0)
            executor.shutdownNow()
        }
    }

    @Test
    fun `失敗理由コードを実行結果から取得する`(@TempDir directory: Path) {
        val secret = ByteArray(32) { it.toByte() }
        val id = ExecutionId(UUID.nameUUIDFromBytes("normal-undetermined".toByteArray()))
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/executions/${id.value}") { exchange ->
            val body = """{"executionId":"${id.value}","status":"FAILED","outputReferences":[],"outputFormatIdentifier":null,"appliedConditions":{},"failureReason":"normal_undetermined"}""".toByteArray()
            exchange.responseHeaders.add("Content-Type", "application/json")
            exchange.sendResponseHeaders(200, body.size.toLong())
            exchange.responseBody.use { it.write(body) }
        }
        server.start()
        val client = WorkerExecutionClient(server.address.port, secret)
        try {
            val found = assertIs<WorkerInquiry.Found>(client.inquire(id))
            assertEquals(WorkerExecutionState.FAILED, found.execution.state)
            assertEquals("normal_undetermined", found.execution.failureReason)
            assertNull(found.execution.outputFormatIdentifier)
            assertEquals(emptyList(), found.execution.outputReferences)
        } finally {
            client.close()
            server.stop(0)
        }
    }
}
