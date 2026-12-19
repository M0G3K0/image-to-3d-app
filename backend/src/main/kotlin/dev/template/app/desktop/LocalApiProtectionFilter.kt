package dev.template.app.desktop

import jakarta.servlet.FilterChain
import jakarta.servlet.http.HttpServletRequest
import jakarta.servlet.http.HttpServletResponse
import org.springframework.web.filter.OncePerRequestFilter
import java.net.URI

/** Applies browser same-origin request checks to desktop API routes. */
class LocalApiProtectionFilter(private val backendAddress: () -> String?) : OncePerRequestFilter() {
    override fun shouldNotFilter(request: HttpServletRequest): Boolean {
        val path = request.requestURI.removePrefix(request.contextPath.orEmpty())
        return path != API_ROOT && !path.startsWith("$API_ROOT/")
    }

    override fun doFilterInternal(
        request: HttpServletRequest,
        response: HttpServletResponse,
        filterChain: FilterChain
    ) {
        val address = backendAddress()
        if (address == null) {
            reject(response, HttpServletResponse.SC_SERVICE_UNAVAILABLE, "application_not_ready")
            return
        }
        val expected = runCatching { URI.create(address) }.getOrNull()
        if (expected == null || expected.scheme != "http" || expected.host != DesktopAppLifecycle.HOST || expected.port !in 1..65535) {
            reject(response, HttpServletResponse.SC_SERVICE_UNAVAILABLE, "application_not_ready")
            return
        }

        val expectedAuthority = "${expected.host}:${expected.port}"
        if (request.getHeader("Host")?.equals(expectedAuthority, ignoreCase = true) != true) {
            reject(response, HttpServletResponse.SC_FORBIDDEN, "same_origin_required")
            return
        }
        if (request.getHeader(FETCH_SITE_HEADER) != SAME_ORIGIN) {
            reject(response, HttpServletResponse.SC_FORBIDDEN, "same_origin_required")
            return
        }

        val origin = request.getHeader(ORIGIN_HEADER)
        if (origin != null && !matchesOrigin(origin, expected)) {
            reject(response, HttpServletResponse.SC_FORBIDDEN, "same_origin_required")
            return
        }
        if (request.method !in SAFE_METHODS && (origin == null || !matchesOrigin(origin, expected))) {
            reject(response, HttpServletResponse.SC_FORBIDDEN, "same_origin_required")
            return
        }

        filterChain.doFilter(request, response)
    }

    private fun matchesOrigin(value: String, expected: URI): Boolean = runCatching {
        val origin = URI.create(value)
        origin.scheme == expected.scheme &&
            origin.host == expected.host &&
            origin.port == expected.port &&
            origin.rawUserInfo == null &&
            origin.rawPath.isNullOrEmpty() &&
            origin.rawQuery == null &&
            origin.rawFragment == null
    }.getOrDefault(false)

    private fun reject(response: HttpServletResponse, status: Int, reason: String) {
        response.status = status
        response.characterEncoding = Charsets.UTF_8.name()
        response.contentType = "application/json"
        response.setHeader("Cache-Control", "no-store")
        response.setHeader("X-Content-Type-Options", "nosniff")
        response.writer.write("{\"reason\":\"$reason\"}")
    }

    companion object {
        private const val API_ROOT = "/api"
        private const val FETCH_SITE_HEADER = "Sec-Fetch-Site"
        private const val ORIGIN_HEADER = "Origin"
        private const val SAME_ORIGIN = "same-origin"
        private val SAFE_METHODS = setOf("GET", "HEAD")
    }
}
