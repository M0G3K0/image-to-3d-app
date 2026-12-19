package dev.template.app.desktop

import dev.template.app.job.JobId
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobListQuery
import dev.template.app.job.JobRepository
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

data class JobInputDisplayResponse(val annotation: String?, val inputImageUrl: String?)

data class JobListResponse(val jobs: List<JobListItemResponse>)

data class JobListItemResponse(
    val jobId: String,
    val createdAt: String?,
    val readable: Boolean,
    val annotation: String?,
    val currentExecutionStatus: String?,
    val hasAvailableResults: Boolean,
    val latestExecutionProblem: String?
)

/** ジョブの記録用説明と、確認済み入力画像の読み取り専用表示を返す。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/jobs")
class JobInputController(
    private val jobs: JobRepository,
    private val inputAssets: JobInputAssetRepository,
    private val jobList: JobListQuery
) {
    /** 保存済み全ジョブの一覧と表示用状態を返す。順序と旧記録の扱いは保存境界に従う。 */
    @GetMapping
    fun list(): ResponseEntity<Any> = try {
        val response = JobListResponse(
            jobList.execute().map { item ->
                JobListItemResponse(
                    jobId = item.jobId.value.toString(),
                    createdAt = item.createdAt,
                    readable = item.readable,
                    annotation = item.annotation,
                    currentExecutionStatus = item.currentExecutionStatus?.name,
                    hasAvailableResults = item.hasAvailableResults,
                    latestExecutionProblem = item.latestExecutionProblem?.name
                )
            }
        )
        ResponseEntity.ok()
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(response)
    } catch (_: Exception) {
        error(HttpStatus.INTERNAL_SERVER_ERROR)
    }

    @GetMapping("/{jobId}/input")
    fun input(@PathVariable jobId: UUID): ResponseEntity<Any> {
        val job = jobs.findById(JobId(jobId)) ?: return error(HttpStatus.NOT_FOUND)
        val hasInputImage = try {
            inputAssets.findByJobId(job.id) != null
        } catch (_: IOException) {
            return error(HttpStatus.INTERNAL_SERVER_ERROR)
        }
        return ResponseEntity.ok()
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(
                JobInputDisplayResponse(
                    annotation = job.input.annotation,
                    inputImageUrl = if (hasInputImage) "/api/jobs/$jobId/input-image" else null
                )
            )
    }

    @GetMapping("/{jobId}/input-image")
    fun inputImage(@PathVariable jobId: UUID): ResponseEntity<Any> {
        val id = JobId(jobId)
        if (jobs.findById(id) == null) return error(HttpStatus.NOT_FOUND)
        val assets = try {
            inputAssets.findByJobId(id)
        } catch (_: IOException) {
            return error(HttpStatus.INTERNAL_SERVER_ERROR)
        } ?: return error(HttpStatus.NOT_FOUND)
        return ResponseEntity.ok()
            .contentType(MediaType.IMAGE_PNG)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(assets.orientedImagePng)
    }

    private fun error(status: HttpStatus): ResponseEntity<Any> = ResponseEntity.status(status)
        .header(HttpHeaders.CACHE_CONTROL, "no-store")
        .build()
}
