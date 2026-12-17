package dev.template.app.worker

import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.storage.FinalizeExecutionResult

/**
 * 検証済みワーカーOBJを、実行の入力版から派生した新しい結果として確定する。
 * ワーカーが返した変換記録を結果に保存する。画面やHTTP経路は扱わない。
 */
class FinalizeAlignedMeshResult(
    private val executions: JobExecutionRepository,
    private val resultFinalizer: FinalizeExecutionResult
) {
    fun execute(
        snapshot: WorkerExecutionSnapshot,
        workspace: WorkerExecutionWorkspace
    ): JobExecution {
        val execution = executions.findExecutionById(snapshot.executionId)
            ?: throw NoSuchElementException("整列実行が見つからない: ${snapshot.executionId}")
        check(execution.processingKind.value == "alignment") { "整列以外の実行はこの経路で確定できない" }
        check(execution.inputVersionId != null) { "整列結果には入力版が必要である" }

        val verified = WorkerExecutionOutputs.verify(snapshot, workspace)
        check(verified.files.size == 1) { "整列結果はOBJファイル一つでなければならない" }
        check(verified.outputFormatIdentifier == "obj") { "整列結果の形式はOBJでなければならない" }
        check(verified.appliedConditions["coordinateTransform"] != null) {
            "整列結果には適用した座標変換の記録が必要である"
        }
        check(verified.appliedConditions["rotationApplied"] != null && verified.appliedConditions["rotationReason"] != null) {
            "整列結果には回転の有無と理由が必要である"
        }

        return resultFinalizer.execute(
            snapshot.executionId,
            verified.files.single(),
            outputFormatIdentifier = verified.outputFormatIdentifier,
            appliedConditions = verified.appliedConditions
        )
    }
}
