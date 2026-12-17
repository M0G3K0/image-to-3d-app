package dev.template.app.storage

import dev.template.app.job.JobId
import java.nio.file.Path

/** 測定したバイト数。完全でない場合は、knownBytesは確認できた範囲だけを表す。 */
data class StorageMeasurement(
    val knownBytes: Long,
    val isComplete: Boolean
)

/** 一つのジョブが所有するアプリ管理ファイルの使用量。 */
data class JobStorageUsage(
    val jobId: JobId,
    val measurement: StorageMeasurement
)

/** 保存先と、全体・ジョブ別・その他に分類したファイル使用量。 */
data class StorageUsage(
    val rootDirectory: Path,
    val total: StorageMeasurement,
    val jobs: List<JobStorageUsage>,
    val other: StorageMeasurement,
    /** ジョブ領域を列挙できなかった場合、一覧にないジョブがある可能性を示す。 */
    val jobListingIsComplete: Boolean
)

/** 保存先と使用量を読み取る境界。 */
fun interface StorageUsageReader {
    fun read(): StorageUsage
}

/** 保存領域の走査結果から利用量の照会結果を作る。 */
class GetStorageUsage(private val reader: StorageUsageReader) {
    fun execute(): StorageUsage = reader.read()
}
