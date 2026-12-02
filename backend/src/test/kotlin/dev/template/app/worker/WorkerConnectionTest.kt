package dev.template.app.worker

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.nio.file.Path
import org.junit.jupiter.api.Test
import kotlin.test.assertFailsWith

class WorkerConnectionTest {
    @Test
    fun `実際に起動したPythonワーカーとHTTPで相互確認する`() {
        WorkerProcess.start(Path.of("..", "worker")).use { worker ->
            kotlin.test.assertTrue(worker.port in 1..65535)
        }
    }

    @Test
    fun `異なる契約版の代役を拒否する`() {
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/handshake") { exchange ->
            exchange.responseHeaders.add("X-Contract-Version", "2")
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
            exchange.responseHeaders.add("X-Contract-Version", "1")
            exchange.responseHeaders.add("X-Worker-Proof", "wrong")
            exchange.sendResponseHeaders(200, -1)
            exchange.close()
        }
        server.start()
        try {
            assertFailsWith<WorkerConnectionException> { WorkerConnection(ByteArray(32)).verify(server.address.port) }
        } finally { server.stop(0) }
    }
}
