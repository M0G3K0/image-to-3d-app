package dev.template.app.desktop

import dev.template.app.job.ExportSelectedVersionAsObj
import dev.template.app.job.JobId
import dev.template.app.job.ResultId
import java.util.UUID
import org.springframework.context.annotation.Profile
import org.springframework.http.ContentDisposition
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.MediaType
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RestController

/** 版IDを明示してダウンロードする。現在位置の再取得で対象を入れ替えない。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/jobs")
class ObjExportController(private val exportSelectedVersionAsObj: ExportSelectedVersionAsObj) {
    @GetMapping("/{jobId}/versions/{versionId}/obj")
    fun export(
        @PathVariable jobId: UUID,
        @PathVariable versionId: UUID
    ): ResponseEntity<ByteArray> {
        val file = exportSelectedVersionAsObj.execute(JobId(jobId), ResultId(versionId))
            ?: return ResponseEntity.status(HttpStatus.NOT_FOUND).build()
        val headers = HttpHeaders().apply {
            contentType = MediaType.APPLICATION_OCTET_STREAM
            contentDisposition = ContentDisposition.attachment().filename(file.fileName).build()
        }
        return ResponseEntity.ok().headers(headers).body(file.contents)
    }
}
