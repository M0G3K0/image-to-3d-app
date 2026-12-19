package dev.template.app.job

import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertFailsWith

class RecordJobInputTest {
    @Test
    fun `ジョブと実行開始時の画像・確定マスク・注記を記録する`() {
        val repository = InMemoryJobRepository()
        val input = JobInput(
            image = ImageReference("image-1"),
            confirmedMask = ConfirmedMaskReference("mask-v1"),
            annotation = "靴の右側"
        )

        val job = RecordJobInput(repository) { JobId(UUID.fromString("00000000-0000-0000-0000-000000000001")) }
            .execute(input)

        val recorded = assertNotNull(repository.findById(job.id))
        assertEquals(job, recorded)
        assertEquals(input.image, recorded.input.image)
        assertEquals(input.confirmedMask, recorded.input.confirmedMask)
        assertEquals(input.annotation, recorded.input.annotation)
    }

    @Test
    fun `実行開始後に編集用マスクを別版へ替えても記録済み入力は変わらない`() {
        val repository = InMemoryJobRepository()
        var editingInput = JobInput(
            image = ImageReference("image-1"),
            confirmedMask = ConfirmedMaskReference("mask-v1"),
            annotation = "開始時の注記"
        )
        val job = RecordJobInput(repository) { JobId(UUID.fromString("00000000-0000-0000-0000-000000000002")) }
            .execute(editingInput)

        editingInput = editingInput.copy(
            confirmedMask = ConfirmedMaskReference("mask-v2"),
            annotation = "編集後の注記"
        )

        val recorded = assertNotNull(repository.findById(job.id))
        assertEquals(ConfirmedMaskReference("mask-v1"), recorded.input.confirmedMask)
        assertEquals("開始時の注記", recorded.input.annotation)
        assertEquals(ConfirmedMaskReference("mask-v2"), editingInput.confirmedMask)
    }


    @Test
    fun `説明の空白だけは説明なしに正規化し500コードポイントを上限とする`() {
        val repository = InMemoryJobRepository()
        val input = JobInput(
            image = ImageReference("image-1"),
            confirmedMask = ConfirmedMaskReference("mask-v1"),
            annotation = "  \n\t"
        )
        val emptyNoteJob = RecordJobInput(repository).execute(input)
        assertEquals(null, assertNotNull(repository.findById(emptyNoteJob.id)).input.annotation)

        val boundary = "🧭".repeat(InputImageAnnotation.MAX_CODE_POINTS)
        val accepted = RecordJobInput(repository).execute(input.copy(annotation = boundary))
        assertEquals(boundary, assertNotNull(repository.findById(accepted.id)).input.annotation)
        assertFailsWith<IllegalArgumentException> {
            RecordJobInput(repository).execute(input.copy(annotation = boundary + "x"))
        }
    }

    private class InMemoryJobRepository : JobRepository {
        private val jobs = mutableMapOf<JobId, JobRecord>()

        override fun save(job: JobRecord) {
            jobs[job.id] = job
        }

        override fun findById(id: JobId): JobRecord? = jobs[id]
    }
}
