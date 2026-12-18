package dev.template.app.worker

import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.storage.FinalizeExecutionResult
import java.math.BigInteger
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import tools.jackson.module.kotlin.jacksonObjectMapper

/** 検証済みの削減結果を、入力版を保持した新しいOBJ版として確定する。 */
class FinalizePolygonReductionResult(
    private val executions: JobExecutionRepository,
    private val resultFinalizer: FinalizeExecutionResult
) {
    fun execute(
        snapshot: WorkerExecutionSnapshot,
        workspace: WorkerExecutionWorkspace
    ): JobExecution {
        val execution = executions.findExecutionById(snapshot.executionId)
            ?: throw NoSuchElementException("削減実行が見つからない: ${snapshot.executionId}")
        check(execution.processingKind.value == PROCESSING_KIND) { "削減以外の実行はこの経路で確定できない" }
        check(execution.inputVersionId != null) { "削減結果には入力版が必要である" }
        check(execution.operationConditions.keys == setOf(TARGET_CONDITION)) {
            "削減実行には目標三角形数だけを指定する"
        }

        val target = execution.operationConditions[TARGET_CONDITION]?.toBigIntegerOrNull()
        check(target != null && target.signum() > 0) { "削減の目標三角形数が不正である" }
        val verified = WorkerExecutionOutputs.verify(snapshot, workspace)
        check(verified.files.size == 1) { "削減結果はOBJファイル一つでなければならない" }
        check(verified.outputFormatIdentifier == "obj") { "削減結果の形式はOBJでなければならない" }

        val inputReference = workspace.inputReferences["mesh"]
            ?: error("削減実行のOBJ入力参照がない")
        val inputPath = resolveWorkspaceFile(workspace, inputReference, "inputs")
        val outputPath = verified.files.single()
        check(countObjTriangles(inputPath) == conditionsCount(verified.appliedConditions, "triangleCountBefore")) {
            "記録された処理前の三角形数が入力OBJと一致しない"
        }
        check(countObjTriangles(outputPath) == conditionsCount(verified.appliedConditions, "triangleCountAfter")) {
            "記録された処理後の三角形数が出力OBJと一致しない"
        }

        val conditions = verified.appliedConditions
        check(!conditions["algorithmVersion"].isNullOrBlank()) { "削減アルゴリズムの版を記録する" }
        check(conditions[TARGET_CONDITION]?.toBigIntegerOrNull() == target) { "記録された削減目標が実行要求と一致しない" }
        val before = conditions["triangleCountBefore"]?.toIntOrNull()
        val after = conditions["triangleCountAfter"]?.toIntOrNull()
        val shortfall = conditions["triangleCountShortfall"]?.toIntOrNull()
        check(before != null && before > 0 && after != null && after > 0 && shortfall != null && shortfall >= 0) {
            "削減前後の三角形数と未達数が不正である"
        }
        check(after <= before) { "削減結果の三角形数は入力を超えてはならない" }
        val expectedShortfall = (BigInteger.valueOf(after.toLong()) - target).max(BigInteger.ZERO)
        check(BigInteger.valueOf(shortfall.toLong()) == expectedShortfall) { "目標未達数が実際の数と一致しない" }

        when (conditions["stopReason"]) {
            "target_reached" -> check(
                BigInteger.valueOf(before.toLong()) > target &&
                    BigInteger.valueOf(after.toLong()) <= target &&
                    shortfall == 0
            ) {
                "目標到達の停止理由と三角形数が一致しない"
            }
            "input_at_or_below_target" -> check(
                BigInteger.valueOf(before.toLong()) <= target && after == before && shortfall == 0
            ) {
                "入力が目標以下の停止理由と三角形数が一致しない"
            }
            "candidate_exhausted" -> check(
                BigInteger.valueOf(before.toLong()) > target &&
                    BigInteger.valueOf(after.toLong()) > target &&
                    shortfall > 0
            ) {
                "候補枯渇の停止理由と三角形数が一致しない"
            }
            else -> error("削減停止理由が不正である")
        }
        val constraints = conditions["stopConstraints"]
            ?: error("削減を止めた制約の記録がない")
        val constraintArray = runCatching { json.readTree(constraints) }
            .getOrElse { throw IllegalStateException("削減停止制約のJSONが不正である", it) }
        check(constraintArray.isArray && constraintArray.all { it.isString }) {
            "削減停止制約は文字列のJSON配列でなければならない"
        }

        return resultFinalizer.execute(
            snapshot.executionId,
            verified.files.single(),
            outputFormatIdentifier = verified.outputFormatIdentifier,
            appliedConditions = conditions
        )
    }

    companion object {
        const val PROCESSING_KIND = "polygon_reduction"
        const val TARGET_CONDITION = "targetTriangleCount"
        private val json = jacksonObjectMapper()
    }

    private fun conditionsCount(conditions: Map<String, String>, key: String): Int =
        conditions[key]?.toIntOrNull() ?: error("削減結果に${key}の数がない")

    private fun resolveWorkspaceFile(workspace: WorkerExecutionWorkspace, reference: String, directory: String): Path {
        check(reference.matches(Regex("$directory/[A-Za-z0-9][A-Za-z0-9._-]{0,127}"))) {
            "削減OBJ参照は${directory}直下に限る"
        }
        val root = workspace.directory.toAbsolutePath().normalize().resolve(directory)
        check(!Files.isSymbolicLink(root)) { "削減OBJの入力フォルダがシンボリックリンクである" }
        val file = root.resolve(reference.substringAfter('/')).normalize()
        check(file.parent == root && !Files.isSymbolicLink(file) && Files.isRegularFile(file, NOFOLLOW_LINKS)) {
            "削減OBJの入力が作業領域内の通常ファイルではない"
        }
        return file
    }

    private fun countObjTriangles(path: Path): Int {
        var count = 0
        Files.newBufferedReader(path).useLines { lines ->
            lines.forEach { line ->
                val tokens = line.substringBefore('#').trim().split(Regex("\\s+")).filter(String::isNotEmpty)
                if (tokens.firstOrNull() == "f") {
                    check(tokens.size == 4) { "削減OBJの面は三角形でなければならない" }
                    count++
                }
            }
        }
        check(count > 0) { "削減OBJに三角形がない" }
        return count
    }
}
