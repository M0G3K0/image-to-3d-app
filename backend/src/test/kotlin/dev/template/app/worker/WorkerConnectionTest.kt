package dev.template.app.worker

import com.sun.net.httpserver.HttpServer
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.nio.file.Files
import java.nio.file.Path
import java.time.Duration
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.junit.jupiter.api.Assertions.assertTimeoutPreemptively
import org.junit.jupiter.api.io.TempDir
import org.junit.jupiter.api.Test
import kotlin.test.assertFailsWith

class WorkerConnectionTest {
    @Test
    fun `実際に起動したPythonワーカーとHTTPで相互確認する`() {
        WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            kotlin.test.assertTrue(worker.port in 1..65535)
            kotlin.test.assertEquals(WorkerStopResult.STOPPED, worker.stop())
        }
    }

    @Test
    fun `選んだワーカーポートが競合したら理由を返して起動を失敗する`() {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { occupied ->
            val failure = assertFailsWith<WorkerConnectionException> {
                WorkerProcess.start(Path.of("..", "worker"), requestedPort = occupied.localPort)
            }

            val messages = generateSequence(failure as Throwable?) { it.cause }.mapNotNull { it.message }.toList()
            kotlin.test.assertTrue(messages.any { it.contains("ワーカー用ポートはすでに使用されています") })
        }
    }

    @Test
    fun `異なる契約版の代役を拒否する`() {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/handshake") { exchange ->
            exchange.responseHeaders.add("X-Contract-Version", "1")
            exchange.sendResponseHeaders(200, -1)
            exchange.close()
        }
        server.start()
        try {
            assertFailsWith<WorkerConnectionException> { WorkerConnection(ByteArray(32)).verify(server.address.port) }
        } finally { server.stop(0) }
    }

    @Test
    fun `同じ契約版でも別の接続先を拒否する`() {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/handshake") { exchange ->
            exchange.responseHeaders.add("X-Contract-Version", WorkerConnection.VERSION)
            exchange.responseHeaders.add("X-Worker-Proof", "wrong")
            exchange.sendResponseHeaders(200, -1)
            exchange.close()
        }
        server.start()
        try {
            assertFailsWith<WorkerConnectionException> { WorkerConnection(ByteArray(32)).verify(server.address.port) }
        } finally { server.stop(0) }
    }

    @Test
    fun `ヘッダー送信後に本体が止まっても期限内に接続を打ち切る`() {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        val release = CountDownLatch(1)
        server.createContext("/handshake") { exchange ->
            try {
                exchange.responseHeaders.add("X-Contract-Version", WorkerConnection.VERSION)
                exchange.sendResponseHeaders(200, 1)
                exchange.responseBody.flush()
                release.await(15, TimeUnit.SECONDS)
            } finally { exchange.close() }
        }
        server.start()
        try {
            assertTimeoutPreemptively(Duration.ofSeconds(8)) {
                assertFailsWith<WorkerConnectionException> {
                    WorkerConnection(ByteArray(32)).verify(server.address.port)
                }
            }
        } finally {
            release.countDown()
            server.stop(0)
        }
    }

    @Test
    fun `応答が停止した子プロセスを起動失敗後に終了する`(@TempDir directory: Path) {
        val packageDir = Files.createDirectories(directory.resolve("worker"))
        Files.writeString(packageDir.resolve("__init__.py"), "")
        Files.writeString(packageDir.resolve("server.py"), """
            import os, sys, time
            from http.server import BaseHTTPRequestHandler, HTTPServer
            sys.stdin.readline()
            with open('child.pid', 'w') as f:
                f.write(str(os.getpid()))
            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.send_header('X-Contract-Version', '4')
                    self.send_header('Content-Length', '1')
                    self.end_headers()
                    self.wfile.flush()
                    time.sleep(30)
                def log_message(self, *args):
                    pass
            server = HTTPServer(('127.0.0.1', 0), Handler)
            print(server.server_port, flush=True)
            server.serve_forever()
        """.trimIndent())
        assertTimeoutPreemptively(Duration.ofSeconds(12)) {
            assertFailsWith<WorkerConnectionException> { WorkerProcess.start(directory) }
        }
        val pid = Files.readString(directory.resolve("child.pid")).toLong()
        kotlin.test.assertFalse(ProcessHandle.of(pid).map { it.isAlive }.orElse(false))
    }

}
