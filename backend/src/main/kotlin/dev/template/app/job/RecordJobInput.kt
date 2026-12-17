package dev.template.app.job

import java.util.UUID

/** 実行開始時の選択値をジョブ記録として保存する。実行状態や永続化方式は扱わない。 */
class RecordJobInput(
    private val jobs: JobRepository,
    private val writes: JobWriteCoordinator = NoOpJobWriteCoordinator,
    private val nextJobId: () -> JobId = { JobId(UUID.randomUUID()) }
) {
    fun execute(input: JobInput): JobRecord {
        val record = JobRecord(
            id = nextJobId(),
            input = JobInputSnapshot.capture(input)
        )
        return writes.withJobWriteLock(record.id) {
            jobs.save(record)
            record
        }
    }
}
