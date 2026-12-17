package dev.template.app.desktop

import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.ConfigurableApplicationContext
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpStatus
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

data class ShutdownResponse(val state: String)

@RestController
@Profile("desktop")
@RequestMapping("/api/app")
class DesktopLifecycleController(
    private val lifecycle: DesktopAppLifecycle,
    private val context: ConfigurableApplicationContext
) {
    @GetMapping("/status")
    fun status(): ResponseEntity<LocalApplicationStatus> =
        lifecycle.status()?.let { ResponseEntity.ok(it) }
            ?: ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE).build()

    @PostMapping("/shutdown")
    fun shutdown(request: HttpServletRequest): ResponseEntity<ShutdownResponse> {
        val expectedOrigin = lifecycle.status()?.backendAddress
        if (expectedOrigin == null || request.getHeader("Origin") != expectedOrigin) {
            return ResponseEntity.status(HttpStatus.FORBIDDEN).build()
        }

        val result = lifecycle.requestShutdown()
        println("APP_SHUTDOWN_RESULT ${result.name}")
        // Keep the response readable in the page before stopping the embedded server.
        Thread({
            try {
                Thread.sleep(EXIT_RESPONSE_GRACE_MILLIS)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
            }
            context.close()
        }, "desktop-app-shutdown").apply {
            isDaemon = true
            start()
        }
        return ResponseEntity.accepted().body(ShutdownResponse(result.name))
    }

    companion object {
        private const val EXIT_RESPONSE_GRACE_MILLIS = 750L
    }
}
