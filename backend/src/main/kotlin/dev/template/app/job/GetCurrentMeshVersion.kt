package dev.template.app.job

/** 保存済みの現在版を取得する照会結果。 */
sealed interface CurrentMeshVersionReadResult {
    data class Found(val versionId: ResultId?) : CurrentMeshVersionReadResult
    data object JobNotFound : CurrentMeshVersionReadResult
}

/** 指定ジョブの保存済み現在版を、履歴選択とフォールバック規則に従って読み取る。 */
class GetCurrentMeshVersion(
    private val jobs: JobRepository,
    private val currentVersions: CurrentVersionRepository
) {
    fun execute(jobId: JobId): CurrentMeshVersionReadResult {
        if (jobs.findById(jobId) == null) return CurrentMeshVersionReadResult.JobNotFound
        return CurrentMeshVersionReadResult.Found(currentVersions.findCurrentVersionByJobId(jobId))
    }
}
