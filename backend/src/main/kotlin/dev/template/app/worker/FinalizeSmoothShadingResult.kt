package dev.template.app.worker

import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.ExecutionFailureReason
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.storage.FinalizeExecutionResult
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path

/** 検証済みの陰影調整OBJを入力版の子として確定する。 */
class FinalizeSmoothShadingResult(
    private val executions: JobExecutionRepository,
    private val resultFinalizer: FinalizeExecutionResult,
    private val outcomes: RecordExecutionOutcome
) {
    /** 法線を定められない失敗を実行記録へ残し、結果版は追加しない。 */
    fun fail(snapshot: WorkerExecutionSnapshot): JobExecution {
        val execution = executions.findExecutionById(snapshot.executionId)
            ?: throw NoSuchElementException("陰影調整実行が見つからない: ${snapshot.executionId}")
        check(execution.processingKind.value == PROCESSING_KIND) { "陰影調整以外の実行はこの経路で失敗確定できない" }
        check(execution.inputVersionId != null) { "陰影調整失敗には保持する入力版が必要である" }
        check(snapshot.state == WorkerExecutionState.FAILED) { "失敗状態でない実行は失敗確定できない" }
        check(snapshot.failureReason == FAILURE_REASON_NORMAL_UNDETERMINED) { "陰影調整の失敗理由が未確定または不正である" }
        check(snapshot.outputReferences.isEmpty() && snapshot.outputFormatIdentifier == null && snapshot.appliedConditions.isEmpty()) {
            "失敗した陰影調整に出力を含めない"
        }
        return outcomes.fail(snapshot.executionId, ExecutionFailureReason.NORMAL_UNDETERMINED)
    }

    fun execute(
        snapshot: WorkerExecutionSnapshot,
        workspace: WorkerExecutionWorkspace
    ): JobExecution {
        val execution = executions.findExecutionById(snapshot.executionId)
            ?: throw NoSuchElementException("陰影調整実行が見つからない: ${snapshot.executionId}")
        check(execution.processingKind.value == PROCESSING_KIND) { "陰影調整以外の実行はこの経路で確定できない" }
        check(execution.inputVersionId != null) { "陰影調整結果には入力版が必要である" }
        check(execution.operationConditions.keys.isEmpty() || execution.operationConditions.keys == setOf(CREASE_ANGLE_CONDITION)) {
            "陰影調整には角のしきい値だけを指定する"
        }
        val requestedAngle = execution.operationConditions[CREASE_ANGLE_CONDITION]?.let { raw ->
            raw.toDoubleOrNull() ?: error("要求された角のしきい値が数値でない")
        } ?: DEFAULT_CREASE_ANGLE_DEGREES
        check(requestedAngle.isFinite() && requestedAngle in 0.0..180.0) { "要求された角のしきい値が不正である" }

        val verified = WorkerExecutionOutputs.verify(snapshot, workspace)
        check(verified.files.size == 1) { "陰影調整結果はOBJファイル一つでなければならない" }
        check(verified.outputFormatIdentifier == "obj") { "陰影調整結果の形式はOBJでなければならない" }
        val conditions = verified.appliedConditions
        check(conditions.keys == setOf(CREASE_ANGLE_CONDITION, "algorithmVersion")) {
            "陰影調整結果には角のしきい値とアルゴリズム版だけを記録する"
        }
        check(conditions["algorithmVersion"] == ALGORITHM_VERSION) { "陰影調整アルゴリズム版の記録が不正である" }
        val appliedAngle = conditions[CREASE_ANGLE_CONDITION]?.toDoubleOrNull()
        check(appliedAngle != null && appliedAngle.isFinite() && appliedAngle == requestedAngle) {
            "記録された角のしきい値が実行要求と一致しない"
        }

        val inputReference = workspace.inputReferences[MESH_INPUT_NAME]
            ?: error("陰影調整実行のOBJ入力参照がない")
        val inputPath = resolveWorkspaceInput(workspace, inputReference)
        val source = inspectObj(inputPath)
        val output = inspectObj(verified.files.single())
        check(output.normals.isNotEmpty()) { "陰影調整結果に法線がない" }
        check(output.normals.all { normal -> normal.all(Double::isFinite) }) { "陰影調整結果の法線が有限値でない" }
        check(source.vertices == output.vertices) { "陰影調整結果で頂点位置または頂点色が変わっている" }
        check(source.faces == output.faces) { "陰影調整結果で面またはテクスチャ座標の参照が変わっている" }

        return resultFinalizer.execute(
            snapshot.executionId,
            verified.files.single(),
            outputFormatIdentifier = verified.outputFormatIdentifier,
            appliedConditions = conditions
        )
    }

    companion object {
        const val PROCESSING_KIND = "smooth_shading"
        const val MESH_INPUT_NAME = "mesh"
        const val CREASE_ANGLE_CONDITION = "creaseAngleDegrees"
        const val ALGORITHM_VERSION = "area-weighted-crease-angle-1"
        const val DEFAULT_CREASE_ANGLE_DEGREES = 30.0
        const val FAILURE_REASON_NORMAL_UNDETERMINED = "normal_undetermined"
        private val inputReferencePattern = Regex("inputs/[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
    }

    private fun resolveWorkspaceInput(workspace: WorkerExecutionWorkspace, reference: String): Path {
        check(inputReferencePattern.matches(reference)) { "陰影調整OBJ参照はinputs直下に限る" }
        val directory = workspace.directory.toAbsolutePath().normalize()
        val workspacesRoot = workspace.workspacesRoot.toAbsolutePath().normalize()
        check(directory.parent == workspacesRoot && directory.fileName.toString() == workspace.executionId.value.toString()) {
            "陰影調整入力の作業領域が実行IDの許可範囲にない"
        }
        val inputsDirectory = directory.resolve("inputs")
        val file = inputsDirectory.resolve(reference.substringAfter('/')).normalize()
        check(!Files.isSymbolicLink(workspacesRoot) && !Files.isSymbolicLink(directory) &&
            !Files.isSymbolicLink(inputsDirectory) && file.parent == inputsDirectory &&
            !Files.isSymbolicLink(file) && Files.isRegularFile(file, NOFOLLOW_LINKS)
        ) { "陰影調整OBJ入力が作業領域内の通常ファイルではない" }
        return file
    }

    private data class ObjGeometry(
        val vertices: List<String>,
        val faces: List<List<Pair<String, String>>>,
        val normals: List<List<Double>>
    )

    private fun inspectObj(path: Path): ObjGeometry {
        check(Files.isRegularFile(path, NOFOLLOW_LINKS) && !Files.isSymbolicLink(path)) {
            "陰影調整OBJが通常ファイルではない"
        }
        val vertices = mutableListOf<String>()
        val faces = mutableListOf<List<Pair<String, String>>>()
        val normals = mutableListOf<List<Double>>()
        try {
            Files.newBufferedReader(path).useLines { lines ->
                lines.forEach { line ->
                    val tokens = line.substringBefore('#').trim().split(Regex("\\s+")).filter(String::isNotEmpty)
                    when (tokens.firstOrNull()) {
                        "v" -> {
                            check(tokens.size in setOf(4, 5, 7, 8)) { "陰影調整OBJの頂点レコードが不正である" }
                            val values = tokens.drop(1).map { it.toDoubleOrNull() }
                            check(values.all { it != null && it.isFinite() }) { "陰影調整OBJの頂点が有限値でない" }
                            vertices += tokens.drop(1).joinToString(" ")
                        }
                        "vn" -> {
                            check(tokens.size == 4) { "陰影調整OBJの法線レコードが不正である" }
                            normals += tokens.drop(1).map { it.toDoubleOrNull() ?: Double.NaN }
                        }
                        "f" -> {
                            check(tokens.size == 4) { "陰影調整OBJの面は三角形でなければならない" }
                            faces += tokens.drop(1).map { reference ->
                                val parts = reference.split('/')
                                check(parts.size <= 3 && parts.firstOrNull().orEmpty().isNotEmpty()) {
                                    "陰影調整OBJの面参照が不正である"
                                }
                                parts[0] to parts.getOrNull(1).orEmpty()
                            }
                        }
                    }
                }
            }
        } catch (failure: IOException) {
            throw IllegalStateException("陰影調整OBJを読み取れない", failure)
        }
        check(vertices.isNotEmpty() && faces.isNotEmpty()) { "陰影調整OBJに頂点または三角形がない" }
        return ObjGeometry(vertices, faces, normals)
    }
}
