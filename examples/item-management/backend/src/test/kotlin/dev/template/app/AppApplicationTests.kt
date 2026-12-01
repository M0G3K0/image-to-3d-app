package dev.template.app
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.BeforeEach
import dev.template.app.application.NoteService
import dev.template.app.support.note
import org.springframework.jdbc.core.JdbcTemplate
import dev.template.app.domain.Note
import dev.template.app.domain.NoteRepository
import org.springframework.beans.factory.annotation.Autowired
import java.util.UUID
import java.util.concurrent.CyclicBarrier
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.springframework.boot.test.context.SpringBootTest
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import org.springframework.boot.test.web.server.LocalServerPort
import org.testcontainers.containers.PostgreSQLContainer
import org.testcontainers.junit.jupiter.Container
import org.testcontainers.junit.jupiter.Testcontainers
import org.springframework.test.context.DynamicPropertyRegistry
import org.springframework.test.context.DynamicPropertySource
import kotlin.test.assertEquals
import kotlin.test.assertTrue

@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class AppApplicationTests {
    companion object {
        @Container @JvmStatic val postgres = PostgreSQLContainer<Nothing>("postgres:17-alpine")
        @DynamicPropertySource @JvmStatic fun db(registry: DynamicPropertyRegistry) {
            registry.add("spring.datasource.url", postgres::getJdbcUrl)
            registry.add("spring.datasource.username", postgres::getUsername)
            registry.add("spring.datasource.password", postgres::getPassword)
        }
    }
    @Autowired lateinit var repository: NoteRepository
    @Autowired lateinit var jdbc: JdbcTemplate
    @BeforeEach fun clearNotes() { jdbc.update("DELETE FROM notes") }
    @LocalServerPort var port: Int = 0
    private val client = HttpClient.newHttpClient()
    @Test fun `登録と完了の結果を一覧から取得し不正入力を拒否する`() {
        val url = "http://localhost:$port/api/notes"
        val post = HttpRequest.newBuilder(URI.create(url)).header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString("""{"content":"integration note"}""")).build()
        val created = client.send(post, HttpResponse.BodyHandlers.ofString())
        assertEquals(201, created.statusCode())
        val id = Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}").find(created.body())!!.value
        val complete = HttpRequest.newBuilder(URI.create("$url/$id/complete")).POST(HttpRequest.BodyPublishers.noBody()).build()
        val completed = client.send(complete, HttpResponse.BodyHandlers.ofString())
        assertEquals(200, completed.statusCode())
        assertTrue(completed.body().contains("\"completed\":true"))
        val missing = HttpRequest.newBuilder(URI.create("$url/00000000-0000-0000-0000-000000000000/complete")).POST(HttpRequest.BodyPublishers.noBody()).build()
        assertEquals(404, client.send(missing, HttpResponse.BodyHandlers.ofString()).statusCode())
        val invalid = HttpRequest.newBuilder(URI.create(url)).header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString("""{"content":" "}""")).build()
        assertEquals(400, client.send(invalid, HttpResponse.BodyHandlers.ofString()).statusCode())
        val get = HttpRequest.newBuilder(URI.create(url)).GET().build()
        assertTrue(client.send(get, HttpResponse.BodyHandlers.ofString()).body().contains("integration note"))
    }
    @Test fun `完了項目を未完了に戻し操作を繰り返しても未完了のまま`() {
        val note = repository.save(note { completed = true })
        val url = "http://localhost:$port/api/notes"
        fun reopen(id: UUID): HttpResponse<String> {
            val request = HttpRequest.newBuilder(URI.create("$url/$id/reopen"))
                .POST(HttpRequest.BodyPublishers.noBody()).build()
            return client.send(request, HttpResponse.BodyHandlers.ofString())
        }

        repeat(2) {
            val response = reopen(note.id)
            assertEquals(200, response.statusCode())
            assertTrue(response.body().contains("\"completed\":false"))
        }
        assertEquals(note.copy(completed = false), repository.findById(note.id))

        val missing = reopen(UUID.randomUUID())
        assertEquals(404, missing.statusCode())
        assertTrue(missing.body().contains("note_not_found"))
    }
    @Test fun `名前の変更は完了状態を保ち保存される`() {
        val url = "http://localhost:$port/api/notes"
        fun send(method: String, path: String, body: String = ""): HttpResponse<String> {
            val builder = HttpRequest.newBuilder(URI.create(url + path)).header("Content-Type", "application/json")
            return client.send(builder.method(method, HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString())
        }
        val created = send("POST", "", """{"content":"before"}""")
        val id = Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}").find(created.body())!!.value
        val renamed = send("PUT", "/$id/content", """{"content":"  first  "}""")
        assertEquals(200, renamed.statusCode())
        assertTrue(renamed.body().contains("\"content\":\"first\""))
        assertTrue(renamed.body().contains("\"completed\":false"))
        assertEquals(200, send("POST", "/$id/complete").statusCode())
        val completed = send("PUT", "/$id/content", """{"content":"second"}""")
        assertEquals(200, completed.statusCode())
        assertTrue(completed.body().contains("\"completed\":true"))
        assertTrue(send("GET", "").body().contains("\"content\":\"second\""))
        assertEquals(400, send("PUT", "/$id/content", """{"content":"  "}""").statusCode())
        assertEquals(400, send("PUT", "/$id/content", "{\"content\":\"${"x".repeat(201)}\"}").statusCode())
        val missing = send("PUT", "/00000000-0000-0000-0000-000000000000/content", """{"content":"x"}""")
        assertEquals(404, missing.statusCode())
        assertTrue(missing.body().contains("note_not_found"))
    }

    @Test fun `名前変更と完了が同時でも両方の変更が残る`() {
        val original = repository.save(note { content = "before" })
        val barrier = CyclicBarrier(2)
        val controlled = object : NoteRepository by repository {
            override fun findById(id: UUID): Note? {
                val note = repository.findById(id)
                barrier.await(10, TimeUnit.SECONDS)
                return note
            }
        }
        val service = NoteService(controlled)
        val pool = Executors.newFixedThreadPool(2)
        try {
            val rename = pool.submit<Note> { service.rename(original.id, "after") }
            val complete = pool.submit<Note> { service.complete(original.id) }
            rename.get(20, TimeUnit.SECONDS)
            complete.get(20, TimeUnit.SECONDS)
        } finally { pool.shutdownNow() }
        val result = repository.findById(original.id)!!
        assertEquals("after", result.content)
        assertTrue(result.completed)
    }

    @Test fun `未完了項目だけを削除し完了済みと存在しない項目を区別する`() {
        val incomplete = repository.save(note { content = "mistaken registration"; completed = false })
        val completed = repository.save(note { content = "finished registration"; completed = true })
        val url = "http://localhost:$port/api/notes"

        fun delete(id: UUID): HttpResponse<String> {
            val request = HttpRequest.newBuilder(URI.create("$url/$id")).DELETE().build()
            return client.send(request, HttpResponse.BodyHandlers.ofString())
        }

        val conflict = delete(completed.id)
        assertEquals(409, conflict.statusCode())
        assertTrue(conflict.body().contains("note_already_completed"))
        val deleted = delete(incomplete.id)
        assertEquals(204, deleted.statusCode())
        assertEquals("", deleted.body())
        val missing = delete(incomplete.id)
        assertEquals(404, missing.statusCode())
        assertTrue(missing.body().contains("note_not_found"))
        val list = client.send(HttpRequest.newBuilder(URI.create(url)).build(), HttpResponse.BodyHandlers.ofString())
        assertEquals(200, list.statusCode())
        assertTrue(incomplete.id.toString() !in list.body())
        assertTrue(completed.id.toString() in list.body())
    }

    @Test fun `一覧は作成日時の降順と同時刻のID順で返る`() {
        val older = repository.save(note())
        val newerLow = repository.save(note { id = UUID.fromString("00000000-0000-0000-0000-000000000001") })
        val newerHigh = repository.save(note { id = UUID.fromString("00000000-0000-0000-0000-000000000002") })
        jdbc.update("UPDATE notes SET created_at = TIMESTAMPTZ '2020-01-01 00:00:00+00' WHERE id = ?", older.id)
        for (id in listOf(newerLow.id, newerHigh.id)) jdbc.update("UPDATE notes SET created_at = TIMESTAMPTZ '2021-01-01 00:00:00+00' WHERE id = ?", id)
        val ids = setOf(older.id, newerLow.id, newerHigh.id)
        assertEquals(listOf(newerLow.id, newerHigh.id, older.id), repository.findAll().map { it.id }.filter { it in ids })
        val response = client.send(HttpRequest.newBuilder(URI.create("http://localhost:$port/api/notes")).GET().build(), HttpResponse.BodyHandlers.ofString())
        assertEquals(200, response.statusCode())
        val positions = listOf(newerLow.id, newerHigh.id, older.id).map { response.body().indexOf(it.toString()) }
        assertTrue(positions.all { it >= 0 })
        assertTrue(positions.zipWithNext().all { (a, b) -> a < b })
    }

    @Test fun `名前変更は同名を許し作成日時と識別子を保つ`() {
        val existing = repository.save(note { content = "同じ名前" })
        val original = repository.save(note { completed = true })
        val before = jdbc.queryForObject("SELECT created_at FROM notes WHERE id = ?", java.time.OffsetDateTime::class.java, original.id)
        val request = HttpRequest.newBuilder(URI.create("http://localhost:$port/api/notes/${original.id}/content"))
            .header("Content-Type", "application/json").PUT(HttpRequest.BodyPublishers.ofString("""{"content":"同じ名前"}""")).build()
        val response = client.send(request, HttpResponse.BodyHandlers.ofString())
        assertEquals(200, response.statusCode())
        assertEquals("同じ名前", repository.findById(original.id)!!.content)
        assertTrue(repository.findById(original.id)!!.completed)
        assertEquals("同じ名前", repository.findById(existing.id)!!.content)
        assertEquals(before, jdbc.queryForObject("SELECT created_at FROM notes WHERE id = ?", java.time.OffsetDateTime::class.java, original.id))
    }

    @Test fun `HTTPは前後の空白を除いて200文字を受け付ける`() {
        val raw = " " + "a".repeat(200) + " "
        val request = HttpRequest.newBuilder(URI.create("http://localhost:$port/api/notes"))
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString("{\"content\":\"$raw\"}")).build()
        assertEquals(201, client.send(request, HttpResponse.BodyHandlers.ofString()).statusCode())
    }

    @Test fun `HTTPは200文字の名前を登録と名前変更で受け付ける`() {
        val content = "a".repeat(200)
        val url = "http://localhost:$port/api/notes"
        val body = "{\"content\":\"$content\"}"
        fun send(method: String, suffix: String) = client.send(
            HttpRequest.newBuilder(URI.create(url + suffix)).header("Content-Type", "application/json")
                .method(method, HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString())
        val created = send("POST", "")
        assertEquals(201, created.statusCode())
        val id = Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}").find(created.body())!!.value
        assertEquals(200, send("PUT", "/$id/content").statusCode())
    }

    @Test fun `絵文字200文字を保存でき201文字と空白だけを拒否する`() {
        val emoji = "👨‍👩‍👧‍👦"
        val url = "http://localhost:$port/api/notes"
        fun request(method: String, suffix: String, content: String) = client.send(
            HttpRequest.newBuilder(URI.create(url + suffix)).header("Content-Type", "application/json")
                .method(method, HttpRequest.BodyPublishers.ofString("{\"content\":\"$content\"}")).build(), HttpResponse.BodyHandlers.ofString())
        val created = request("POST", "", "  " + emoji.repeat(200) + "  ")
        assertEquals(201, created.statusCode())
        val id = Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}").find(created.body())!!.value
        assertEquals(emoji.repeat(200), repository.findById(UUID.fromString(id))!!.content)
        assertEquals(400, request("POST", "", emoji.repeat(201)).statusCode())
        assertEquals(400, request("PUT", "/$id/content", "  ").statusCode())
        assertEquals(200, request("PUT", "/$id/content", "  " + emoji.repeat(200) + "  ").statusCode())
        assertEquals(400, request("PUT", "/$id/content", emoji.repeat(201)).statusCode())
    }

    @Test fun `既存データを保って名前の保存先を移行する`() {
        val schema = "migration_" + UUID.randomUUID().toString().replace("-", "")
        fun flyway(target: String?) = org.flywaydb.core.Flyway.configure()
            .dataSource(postgres.jdbcUrl, postgres.username, postgres.password)
            .schemas(schema).defaultSchema(schema).locations("classpath:db/migration")
            .apply { if (target != null) target(target) }.load()
        try {
            flyway("1").migrate()
            val id = UUID.randomUUID()
            jdbc.update("INSERT INTO $schema.notes (id, content, completed) VALUES (?, ?, ?)", id, "既存項目", true)
            val createdAt = jdbc.queryForObject("SELECT created_at FROM $schema.notes WHERE id = ?", java.time.OffsetDateTime::class.java, id)
            flyway(null).migrate()
            assertEquals(createdAt, jdbc.queryForObject("SELECT created_at FROM $schema.notes WHERE id = ?", java.time.OffsetDateTime::class.java, id))
            assertEquals("既存項目", jdbc.queryForObject("SELECT content FROM $schema.notes WHERE id = ?", String::class.java, id))
            assertEquals(true, jdbc.queryForObject("SELECT completed FROM $schema.notes WHERE id = ?", Boolean::class.java, id))
            val family = "👨‍👩‍👧‍👦".repeat(200)
            jdbc.update("UPDATE $schema.notes SET content = ? WHERE id = ?", family, id)
            assertEquals(family, jdbc.queryForObject("SELECT content FROM $schema.notes WHERE id = ?", String::class.java, id))
        } finally { jdbc.execute("DROP SCHEMA IF EXISTS $schema CASCADE") }
    }

}
