package dev.template.app.desktop

import org.springframework.mock.web.MockHttpServletRequest
import org.springframework.mock.web.MockHttpServletResponse
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import jakarta.servlet.FilterChain

class LocalApiProtectionFilterTest {
    private val backendOrigin = "http://127.0.0.1:43126"

    @Test
    fun `same-origin API request passes and does not require an Origin header for reads`() {
        val response = invoke("GET", "/api/app/status", fetchSite = "same-origin")

        assertTrue(response.chainReached)
        assertEquals(200, response.status)
    }

    @Test
    fun `same-origin mutation requires its exact Origin`() {
        val accepted = invoke("POST", "/api/app/shutdown", fetchSite = "same-origin", origin = backendOrigin)
        val missingOrigin = invoke("POST", "/api/app/shutdown", fetchSite = "same-origin")
        val foreignOrigin = invoke("POST", "/api/app/shutdown", fetchSite = "same-origin", origin = "http://localhost:43126")

        assertTrue(accepted.chainReached)
        assertRejected(missingOrigin)
        assertRejected(foreignOrigin)
    }

    @Test
    fun `cross-site and missing Fetch Metadata are rejected for every API path`() {
        val paths = listOf(
            "/api/app/status",
            "/api/drafts/current",
            "/api/drafts/id/confirm",
            "/api/jobs/id/input",
            "/api/jobs/id/versions/version/mesh",
            "/api/jobs/id/undo",
            "/api/jobs/id"
        )

        paths.forEach { path ->
            assertRejected(invoke("GET", path, fetchSite = "cross-site", origin = "https://attacker.example"))
            assertRejected(invoke("GET", path, fetchSite = null))
        }
    }

    @Test
    fun `request Host must identify the actual loopback backend`() {
        assertRejected(invoke("GET", "/api/app/status", fetchSite = "same-origin", host = "localhost:43126"))
        assertRejected(invoke("GET", "/api/app/status", fetchSite = "same-origin", host = null))
    }

    @Test
    fun `static application files bypass the API guard`() {
        val response = invoke("GET", "/", fetchSite = null)

        assertTrue(response.chainReached)
        assertEquals(200, response.status)
    }

    private fun invoke(
        method: String,
        path: String,
        fetchSite: String?,
        origin: String? = null,
        host: String? = "127.0.0.1:43126"
    ): FilterResult {
        val request = MockHttpServletRequest(method, path).apply {
            serverName = "127.0.0.1"
            serverPort = 43126
            host?.let { addHeader("Host", it) }
            fetchSite?.let { addHeader("Sec-Fetch-Site", it) }
            origin?.let { addHeader("Origin", it) }
        }
        val response = MockHttpServletResponse()
        var chainReached = false
        val filter = LocalApiProtectionFilter { backendOrigin }
        filter.doFilter(request, response, FilterChain { _, _ -> chainReached = true })
        return FilterResult(response.status, response.contentAsString, chainReached)
    }

    private fun assertRejected(result: FilterResult) {
        assertFalse(result.chainReached)
        assertEquals(403, result.status)
        assertEquals("{\"reason\":\"same_origin_required\"}", result.body)
    }

    private data class FilterResult(val status: Int, val body: String, val chainReached: Boolean)
}
