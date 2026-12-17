package dev.template.app.worker

import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.storage.FinalizeExecutionResult

/** 検証済みの手動補正版OBJを入力版の子として確定し、操作と変換の記録を保存する。 */
class FinalizeManualMeshAdjustmentResult(
    private val executions: JobExecutionRepository,
    private val resultFinalizer: FinalizeExecutionResult
) {
    fun execute(
        snapshot: WorkerExecutionSnapshot,
        workspace: WorkerExecutionWorkspace
    ): JobExecution {
        val execution = executions.findExecutionById(snapshot.executionId)
            ?: throw NoSuchElementException("手動補正実行が見つからない: ${snapshot.executionId}")
        check(execution.processingKind.value == PROCESSING_KIND) { "手動補正以外の実行はこの経路で確定できない" }
        check(execution.inputVersionId != null) { "手動補正結果には入力版が必要である" }

        val verified = WorkerExecutionOutputs.verify(snapshot, workspace)
        check(verified.files.size == 1) { "手動補正結果はOBJファイル一つでなければならない" }
        check(verified.outputFormatIdentifier == "obj") { "手動補正結果の形式はOBJでなければならない" }
        val conditions = verified.appliedConditions
        check(conditions["coordinateTransform"] != null) { "手動補正結果には座標変換の記録が必要である" }
        when (conditions["manualAdjustment"]) {
            "rotate" -> {
                check(execution.operationConditions["adjustment"] == "rotate") { "要求された補正操作と結果が一致しない" }
                val axis = conditions["rotationAxis"]
                check(axis == "x" || axis == "y" || axis == "z") { "回転軸の記録が必要である" }
                check(axis == execution.operationConditions["axis"]) { "回転軸の記録が要求と一致しない" }
                check(conditions["rotationDegrees"]?.toDoubleOrNull()?.isFinite() == true) {
                    "回転角度の記録が必要である"
                }
                check(conditions["rotationDegrees"] == execution.operationConditions["angleDegrees"]) {
                    "回転角度の記録が要求と一致しない"
                }
                check(conditions["normalTransform"] == "rotation_$axis") {
                    "法線へ適用した回転の記録が不正である"
                }
                check(conditions["faceWindingReversed"] == "false") { "回転で面の頂点順を反転しない" }
            }
            "mirror_left_right" -> {
                check(execution.operationConditions == mapOf("adjustment" to "mirror_left_right")) {
                    "要求された補正操作と結果が一致しない"
                }
                check(conditions["mirrorAxis"] == "x") { "左右反転軸の記録が必要である" }
                check(conditions["normalTransform"] == "reflection_x") { "法線へ適用した反転の記録が不正である" }
                check(conditions["faceWindingReversed"] == "true") { "左右反転では面の頂点順を反転する" }
            }
            else -> error("手動補正の種類が不正である")
        }

        return resultFinalizer.execute(
            snapshot.executionId,
            verified.files.single(),
            outputFormatIdentifier = verified.outputFormatIdentifier,
            appliedConditions = conditions
        )
    }

    companion object {
        const val PROCESSING_KIND = "manual_adjustment"
    }
}
