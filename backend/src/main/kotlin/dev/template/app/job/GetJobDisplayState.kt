package dev.template.app.job

/** 現在の実行、利用可能な結果、直近の失敗・中止を別々に返す画面向け照会結果。 */
data class JobDisplayState(
    val currentExecution: CurrentExecutionDisplay?,
    val hasAvailableResults: Boolean,
    val latestFailureOrCancellation: LatestExecutionProblem?
)

/** 現在の実行状態。確認不能は処理中と区別して返す。 */
enum class CurrentExecutionStatus {
    RUNNING,
    OUTCOME_UNKNOWN
}

/** 画面向けの現在の実行情報。 */
data class CurrentExecutionDisplay(
    val executionId: ExecutionId,
    val processingName: String,
    val status: CurrentExecutionStatus,
    val cancellationRequested: Boolean
)

/** 直近の失敗または中止の種類。 */
enum class LatestExecutionProblemKind {
    FAILED,
    CANCELLED
}

/** 画面向けの直近の失敗・中止情報。 */
data class LatestExecutionProblem(
    val executionId: ExecutionId,
    val processingName: String,
    val outcome: LatestExecutionProblemKind
)

/** 保存済みの実行・結果から、画面表示用の状態を組み立てる。 */
class GetJobDisplayState(
    private val jobs: JobRepository,
    private val executions: JobExecutionRepository
) {
    /**
     * 指定ジョブの状態を三つの軸に分けて返す。
     * 実行一覧の順序はリポジトリ契約に従い、直近の問題を選ぶ。
     *
     * @throws NoSuchElementException 指定ジョブが存在しない場合。
     * @throws IllegalStateException 一つのジョブに複数の未終端実行がある場合。
     */
    fun execute(jobId: JobId): JobDisplayState {
        if (jobs.findById(jobId) == null) {
            throw NoSuchElementException("ジョブが見つからない: $jobId")
        }

        val jobExecutions = executions.findExecutionsByJobId(jobId)
        val unfinished = jobExecutions.filterNot { it.status.isTerminal }
        check(unfinished.size <= 1) { "一つのジョブに未終端の実行が複数ある" }

        val current = unfinished.singleOrNull()?.toCurrentExecutionDisplay()
        val latestProblem = jobExecutions
            .lastOrNull { it.status == ExecutionStatus.FAILED || it.status == ExecutionStatus.CANCELLED }
            ?.toLatestExecutionProblem()
        val hasAvailableResults = executions.findAvailableResultsByJobId(jobId).isNotEmpty()

        return JobDisplayState(
            currentExecution = current,
            hasAvailableResults = hasAvailableResults,
            latestFailureOrCancellation = latestProblem
        )
    }

    private fun JobExecution.toCurrentExecutionDisplay() = CurrentExecutionDisplay(
        executionId = id,
        processingName = processingKind.value,
        status = when (status) {
            ExecutionStatus.RUNNING -> CurrentExecutionStatus.RUNNING
            ExecutionStatus.OUTCOME_UNKNOWN -> CurrentExecutionStatus.OUTCOME_UNKNOWN
            else -> error("終端状態は現在の実行として表示しない")
        },
        cancellationRequested = cancellationRequested
    )

    private fun JobExecution.toLatestExecutionProblem() = LatestExecutionProblem(
        executionId = id,
        processingName = processingKind.value,
        outcome = when (status) {
            ExecutionStatus.FAILED -> LatestExecutionProblemKind.FAILED
            ExecutionStatus.CANCELLED -> LatestExecutionProblemKind.CANCELLED
            else -> error("失敗または中止以外は直近の問題として表示しない")
        }
    )
}
