package dev.template.app.job

/** 下書き確定の途中で失敗した、新規の未開始ジョブだけを補償削除する境界。 */
fun interface DiscardUnstartedJob {
    fun execute(jobId: JobId)
}
