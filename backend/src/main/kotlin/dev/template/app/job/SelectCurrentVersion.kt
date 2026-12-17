package dev.template.app.job

/** 履歴から現在位置を移す。メッシュ版やundo/redoの状態は変更しない。 */
class SelectCurrentVersion(private val versions: CurrentVersionRepository) {
    /** 指定したジョブ内の登録済み版を現在位置にする。 */
    fun execute(jobId: JobId, versionId: ResultId) = versions.selectCurrentVersion(jobId, versionId)
}
