package dev.template.app

import org.junit.jupiter.api.Test
import org.junit.jupiter.api.BeforeEach
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.jdbc.core.JdbcTemplate
import dev.template.app.support.equipment
import java.util.UUID
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.web.server.LocalServerPort
import org.springframework.test.context.DynamicPropertyRegistry
import org.springframework.test.context.DynamicPropertySource
import org.testcontainers.containers.PostgreSQLContainer
import org.testcontainers.junit.jupiter.Container
import org.testcontainers.junit.jupiter.Testcontainers
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.util.concurrent.Executors
import java.util.concurrent.CyclicBarrier
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlin.test.assertFailsWith
import org.springframework.dao.DataIntegrityViolationException

@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class EquipmentApiTest {
    companion object {
        @Container @JvmStatic val postgres = PostgreSQLContainer<Nothing>("postgres:17-alpine")
        @DynamicPropertySource @JvmStatic fun db(registry: DynamicPropertyRegistry) {
            registry.add("spring.datasource.url", postgres::getJdbcUrl)
            registry.add("spring.datasource.username", postgres::getUsername)
            registry.add("spring.datasource.password", postgres::getPassword)
        }
    }
    @Autowired lateinit var jdbc: JdbcTemplate
    @BeforeEach fun clearEquipment() { jdbc.update("DELETE FROM equipment") }
    @LocalServerPort var port = 0
    private val client = HttpClient.newHttpClient()
    private fun send(method: String, path: String, body: String = ""): HttpResponse<String> {
        val request = HttpRequest.newBuilder(URI.create("http://localhost:$port/api/equipment$path"))
            .header("Content-Type", "application/json").method(method, HttpRequest.BodyPublishers.ofString(body)).build()
        return client.send(request, HttpResponse.BodyHandlers.ofString())
    }
    private fun id(body: String) = Regex("[0-9a-f]{8}-[0-9a-f-]{27,}").find(body)!!.value

    @Test fun `登録から貸出と返却まで一覧に反映し不正入力を拒否する`() {
        val invalidName = send("POST", "", """{"name":" "}""")
        assertEquals(400, invalidName.statusCode())
        assertTrue(invalidName.body().contains("invalid_name"))
        val created = send("POST", "", """{"name":" プロジェクター "}""")
        assertEquals(201, created.statusCode())
        assertTrue(created.body().contains("\"name\":\"プロジェクター\""))
        assertTrue(created.body().contains("\"borrower\":null"))
        assertTrue(created.body().contains("\"loanId\":null"))
        val equipmentId = id(created.body())
        assertEquals(400, send("POST", "/$equipmentId/loans", """{"borrower":" "}""").statusCode())
        val loan = send("POST", "/$equipmentId/loans", """{"borrower":"田中"}""")
        assertEquals(200, loan.statusCode())
        assertTrue(loan.body().contains("\"borrower\":\"田中\""))
        val loanId = Regex("\"loanId\":\"([^\"]+)\"").find(loan.body())!!.groupValues[1]
        assertTrue(send("GET", "").body().contains("田中"))
        assertEquals(409, send("POST", "/$equipmentId/loans", """{"borrower":"佐藤"}""").statusCode())
        val returned = send("POST", "/$equipmentId/loans/$loanId/return")
        assertEquals(200, returned.statusCode())
        assertTrue(returned.body().contains("\"borrower\":null"))
        assertTrue(returned.body().contains("\"loanId\":null"))
        val next = send("POST", "/$equipmentId/loans", """{"borrower":"佐藤"}""")
        assertEquals(200, next.statusCode())
        assertEquals(409, send("POST", "/$equipmentId/loans/$loanId/return").statusCode())
        assertTrue(send("GET", "").body().contains("佐藤"))
        assertEquals(404, send("POST", "/00000000-0000-0000-0000-000000000000/loans", """{"borrower":"田中"}""").statusCode())
    }
    @Test fun `名前変更は登録と同じ条件で保存し貸出中は拒否する`() {
        val item = equipment { borrower = null; loanId = null }
        jdbc.update("INSERT INTO equipment (id, name) VALUES (?, ?)", item.id, item.name)
        val path = "/${item.id}/name"
        assertEquals(400, send("PUT", path, """{"name":" "}""").statusCode())
        assertEquals(400, send("PUT", path, """{"name":"${"😀".repeat(201)}"}""").statusCode())
        val renamed = send("PUT", path, """{"name":" ${"😀".repeat(200)} "}""")
        assertEquals(200, renamed.statusCode())
        assertTrue(send("GET", "").body().contains("😀".repeat(200)))
        assertEquals(200, send("POST", "/${item.id}/loans", """{"borrower":"田中"}""").statusCode())
        val conflict = send("PUT", path, """{"name":"変更不可"}""")
        assertEquals(409, conflict.statusCode())
        assertTrue(conflict.body().contains("loan_conflict"))
        assertTrue(send("GET", "").body().contains("😀".repeat(200)))
        assertEquals(404, send("PUT", "/${UUID.randomUUID()}/name", """{"name":"備品"}""").statusCode())
    }

    @Test fun `貸出と返却の失敗は理由を含む応答を返す`() {
        val available = equipment { borrower = null; loanId = null }
        jdbc.update("INSERT INTO equipment (id, name) VALUES (?, ?)", available.id, available.name)
        val invalid = send("POST", "/${available.id}/loans", """{"borrower":" "}""")
        assertEquals(400, invalid.statusCode())
        assertTrue(invalid.body().contains("invalid_name"))
        val conflict = send("POST", "/${available.id}/loans/${UUID.randomUUID()}/return")
        assertEquals(409, conflict.statusCode())
        assertTrue(conflict.body().contains("loan_conflict"))
        val missing = send("POST", "/${UUID.randomUUID()}/loans", """{"borrower":"田中"}""")
        assertEquals(404, missing.statusCode())
        assertTrue(missing.body().contains("equipment_not_found"))
    }

    @Test fun `借り手と貸出IDが片方だけの状態はDBに保存できない`() {
        val itemId = UUID.randomUUID()
        assertFailsWith<DataIntegrityViolationException> {
            jdbc.update("INSERT INTO equipment (id, name, borrower, loan_id) VALUES (?, ?, ?, ?)", itemId, "備品", "田中", null)
        }
        val otherId = UUID.randomUUID()
        assertFailsWith<DataIntegrityViolationException> {
            jdbc.update("INSERT INTO equipment (id, name, borrower, loan_id) VALUES (?, ?, ?, ?)", otherId, "備品", null, UUID.randomUUID())
        }
    }

    @Test fun `不正な入力は対象なしや貸出中より先に拒否する`() {
        val missing = send("POST", "/${UUID.randomUUID()}/loans", """{"borrower":" "}""")
        assertEquals(400, missing.statusCode())
        assertTrue(missing.body().contains("invalid_name"))
        val item = equipment { borrower = "田中"; loanId = UUID.randomUUID() }
        jdbc.update("INSERT INTO equipment (id, name, borrower, loan_id) VALUES (?, ?, ?, ?)", item.id, item.name, item.borrower, item.loanId)
        val invalid = send("POST", "/${item.id}/loans", """{"borrower":" "}""")
        assertEquals(400, invalid.statusCode())
        assertTrue(invalid.body().contains("invalid_name"))
    }

    @Test fun `アプリで保存した境界値は再構成して一覧から読める`() {
        val name = "😀".repeat(200)
        val created = send("POST", "", """{"name":" $name "}""")
        assertEquals(201, created.statusCode())
        val equipmentId = id(created.body())
        val lent = send("POST", "/$equipmentId/loans", """{"borrower":" $name "}""")
        assertEquals(200, lent.statusCode())
        val list = send("GET", "")
        assertEquals(200, list.statusCode())
        assertTrue(list.body().contains("\"name\":\"$name\""))
        assertTrue(list.body().contains("\"borrower\":\"$name\""))
        val loanId = Regex("\"loanId\":\"([^\"]+)\"").find(lent.body())!!.groupValues[1]
        assertEquals(200, send("POST", "/$equipmentId/loans/$loanId/return").statusCode())
        assertEquals(200, send("GET", "").statusCode())
    }

    @Test fun `同じ備品への同時貸出は一件だけ成功する`() {
        val item = equipment { name = "カメラ" }
        jdbc.update("INSERT INTO equipment (id, name) VALUES (?, ?)", item.id, item.name)
        val equipmentId = item.id.toString()
        val barrier = CyclicBarrier(2)
        val pool = Executors.newFixedThreadPool(2)
        try {
            val results = listOf("田中", "佐藤").map { name -> pool.submit<Int> {
                barrier.await()
                send("POST", "/$equipmentId/loans", """{"borrower":"$name"}""").statusCode()
            } }.map { it.get() }.sorted()
            assertEquals(listOf(200, 409), results)
            assertEquals(1, jdbc.queryForObject("SELECT count(*) FROM equipment WHERE id = ? AND borrower IS NOT NULL AND loan_id IS NOT NULL", Int::class.java, item.id))
        } finally { pool.shutdownNow() }
    }
}
