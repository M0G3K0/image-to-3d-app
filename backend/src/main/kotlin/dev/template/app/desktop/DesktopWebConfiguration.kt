package dev.template.app.desktop

import org.springframework.beans.factory.annotation.Value
import org.springframework.context.annotation.Configuration
import org.springframework.context.annotation.Profile
import org.springframework.core.io.FileSystemResource
import org.springframework.core.io.Resource
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.RestController
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer
import java.nio.file.Path

@Configuration
@Profile("desktop")
class DesktopWebConfiguration(
    @Value("\${app.frontend-directory}") frontendDirectory: Path
) : WebMvcConfigurer {
    private val frontendRoot = frontendDirectory.toAbsolutePath().normalize()

    override fun addResourceHandlers(registry: ResourceHandlerRegistry) {
        registry.addResourceHandler("/**")
            .addResourceLocations(frontendRoot.toUri().toString())
    }

    fun indexResource(): Resource = FileSystemResource(frontendRoot.resolve("index.html"))
}

@RestController
@Profile("desktop")
class DesktopIndexController(private val web: DesktopWebConfiguration) {
    @GetMapping("/", produces = ["text/html"])
    fun index(): Resource = web.indexResource()
}
