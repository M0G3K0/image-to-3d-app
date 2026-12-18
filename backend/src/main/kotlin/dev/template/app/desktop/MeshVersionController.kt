package dev.template.app.desktop

import dev.template.app.job.GetMeshVersion
import dev.template.app.job.JobId
import dev.template.app.job.MeshVersionReadResult
import dev.template.app.job.ResultId
import java.io.IOException
import java.util.UUID
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.MediaType
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

/** ビューポート向けに、指定した確定版のOBJを添付扱いにせず返す。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/jobs")
class MeshVersionController(private val getMeshVersion: GetMeshVersion) {
    @GetMapping("/{jobId}/versions/{versionId}/mesh")
    fun read(
        @PathVariable jobId: UUID,
        @PathVariable versionId: UUID
    ): ResponseEntity<ByteArray> {
        val result = try {
            getMeshVersion.execute(JobId(jobId), ResultId(versionId))
        } catch (_: IOException) {
            return error(HttpStatus.INTERNAL_SERVER_ERROR)
        }

        return when (result) {
            is MeshVersionReadResult.Found -> ResponseEntity.ok()
                .contentType(MediaType.parseMediaType("text/plain;charset=UTF-8"))
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .body(result.contents)
            MeshVersionReadResult.NotFound -> error(HttpStatus.NOT_FOUND)
            is MeshVersionReadResult.UnsupportedFormat -> error(HttpStatus.UNSUPPORTED_MEDIA_TYPE)
        }
    }

    private fun error(status: HttpStatus): ResponseEntity<ByteArray> = ResponseEntity.status(status)
        .header(HttpHeaders.CACHE_CONTROL, "no-store")
        .build()
}
