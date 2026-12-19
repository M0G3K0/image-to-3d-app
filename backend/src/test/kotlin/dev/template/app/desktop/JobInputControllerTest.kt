package dev.template.app.desktop

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobListQuery
import dev.template.app.job.JobInputAssets
import dev.template.app.job.JobInputSnapshot
import dev.template.app.job.JobRecord
import dev.template.app.job.JobRepository
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import org.springframework.http.HttpHeaders
import org.springframework.http.MediaType
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.content
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.header
import org.springframework.test.web.servlet.result.MockMvcResultMatchers.status
import org.springframework.test.web.servlet.setup.MockMvcBuilders
import tools.jackson.module.kotlin.jacksonObjectMapper

class JobInputControllerTest {
    @Test
    fun `ジョブの入力画像と説明をキャッシュしない読取専用経路で返す`() {
        val id = JobId(UUID.fromString("00000000-0000-0000-0000-000000000011"))
        val job = JobRecord(
            id,
            JobInputSnapshot(ImageReference("image"), ConfirmedMaskReference("mask"), "裏側を確認してください。")
        )
        val bytes = byteArrayOf(1, 2, 3)
        val jobs = object : JobRepository {
            override fun save(job: JobRecord) = Unit
            override fun findById(id: JobId) = job.takeIf { it.id == id }
        }
        val assets = object : JobInputAssetRepository {
            override fun storeForJob(jobId: JobId, assets: JobInputAssets): JobRecord = error("not used")
            override fun findByJobId(jobId: JobId) = if (jobId == id) {
                JobInputAssets(byteArrayOf(4), bytes, byteArrayOf(5), 1, 1)
            } else null
        }
        val mvc: MockMvc = MockMvcBuilders.standaloneSetup(JobInputController(jobs, assets, JobListQuery { emptyList() })).build()

        val json = mvc.perform(get("/api/jobs/${id.value}/input"))
            .andExpect(status().isOk)
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andReturn().response.contentAsString
        assertEquals("裏側を確認してください。", jacksonObjectMapper().readValue(json, JobInputDisplayResponse::class.java).annotation)

        mvc.perform(get("/api/jobs/${id.value}/input-image"))
            .andExpect(status().isOk)
            .andExpect(content().contentType(MediaType.IMAGE_PNG))
            .andExpect(header().string(HttpHeaders.CACHE_CONTROL, "no-store"))
            .andExpect(content().bytes(bytes))
    }
}
