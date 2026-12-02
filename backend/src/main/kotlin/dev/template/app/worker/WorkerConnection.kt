package dev.template.app.worker

import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Duration
import java.util.HexFormat
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** 起動したワーカーの契約版と同一性を、毎回異なるチャレンジで検証する。 */
class WorkerConnection(private val secret: ByteArray) {
    init {
        require(secret.size == 32) { "Worker secret must be 32 bytes" }
    }

    fun verify(port: Int) {
        require(port in 1..65535) { "Invalid worker port" }
        val challenge = HexFormat.of().formatHex(ByteArray(32).also { SecureRandom().nextBytes(it) })
        val request = HttpRequest.newBuilder(URI("http://127.0.0.1:$port/handshake"))
            .timeout(Duration.ofSeconds(3))
            .header("X-Contract-Version", VERSION)
            .header("X-Challenge", challenge)
            .GET().build()
        val client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build()
        val response = try {
            client.send(request, HttpResponse.BodyHandlers.discarding())
        } catch (e: Exception) {
            if (e is InterruptedException) Thread.currentThread().interrupt()
            throw WorkerConnectionException("Worker connection failed", e)
        }
        if (response.statusCode() != 200 || response.headers().firstValue("X-Contract-Version").orElse("") != VERSION) {
            throw WorkerConnectionException("Worker contract version mismatch or handshake failed")
        }
        val proof = response.headers().firstValue("X-Worker-Proof").orElse("")
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret, "HmacSHA256"))
        val expected = HexFormat.of().formatHex(mac.doFinal("$VERSION:$challenge".toByteArray(StandardCharsets.US_ASCII)))
        if (!MessageDigest.isEqual(expected.toByteArray(StandardCharsets.US_ASCII), proof.toByteArray(StandardCharsets.US_ASCII))) {
            throw WorkerConnectionException("Worker identity verification failed")
        }
    }

    companion object { const val VERSION = "1" }
}

class WorkerConnectionException(message: String, cause: Throwable? = null) : Exception(message, cause)
