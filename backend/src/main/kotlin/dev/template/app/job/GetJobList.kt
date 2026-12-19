package dev.template.app.job

/**
 * ジョブ一覧用の状態要約。作成日時順は保存境界が保証し、日時のない旧記録はnullで示す。
 */
data class JobListItem(
    val jobId: JobId,
    val createdAt: String?,
    val readable: Boolean,
    val annotation: String?,
    val currentExecutionStatus: CurrentExecutionStatus?,
    val hasAvailableResults: Boolean,
    val latestExecutionProblem: LatestExecutionProblemKind?
)

/** 画面向けのジョブ一覧を組み立てる問い合わせ境界。 */
fun interface JobListQuery {
    fun execute(): List<JobListItem>
}

/** 保存済みジョブ一覧と各ジョブの状態から、画面向け要約を作る。 */
class GetJobList(
    private val jobs: JobListRepository,
    private val displayState: GetJobDisplayState
) : JobListQuery {
    override fun execute(): List<JobListItem> = jobs.findAll().map { entry ->
        val state = entry.job?.let { runCatching { displayState.execute(it.id) }.getOrNull() }
        JobListItem(
            jobId = entry.jobId,
            createdAt = entry.createdAt?.toString(),
            readable = entry.job != null && state != null,
            annotation = entry.job?.input?.annotation,
            currentExecutionStatus = state?.currentExecution?.status,
            hasAvailableResults = state?.hasAvailableResults ?: false,
            latestExecutionProblem = state?.latestExecutionProblem?.outcome
        )
    }
}
