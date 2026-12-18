package dev.template.app.quality

import dev.template.app.job.AvailableResult
import dev.template.app.job.JobId
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.StoredGeneratedInput
import java.time.Instant
import java.util.UUID
import tools.jackson.databind.ObjectMapper
import tools.jackson.module.kotlin.jacksonObjectMapper

data class GenerationComparisonRequest(
    val jobId: JobId,
    val generatedInputId: UUID,
    val modelVersion: String,
    val evaluationSubject: String,
    val evaluationCriterion: String,
    val deficiencyDescription: String,
    val deficiencyStage: String,
    val trialFrameDescription: String,
    val trialFrameSetBy: String,
    val candidateConditions: Map<String, String>
) {
    init {
        require(modelVersion.isNotBlank()) { "比較するモデルの版を指定する" }
        require(evaluationSubject.isNotBlank() && evaluationCriterion.isNotBlank()) { "評価対象と観点を記録する" }
        require(deficiencyDescription.isNotBlank() && deficiencyStage.isNotBlank()) { "観察した不足と段階を記録する" }
        require(trialFrameDescription.isNotBlank() && trialFrameSetBy.isNotBlank()) { "試行枠と設定者を記録する" }
        require(candidateConditions.isNotEmpty()) { "候補側で変更する条件を指定する" }
        require(candidateConditions.keys == setOf(MARCHING_CUBES_RESOLUTION)) {
            "現在の生成アダプターが扱う条件だけを指定できる"
        }
        val resolution = candidateConditions[MARCHING_CUBES_RESOLUTION]?.toIntOrNull()
        require(resolution != null && resolution > 0 && resolution.toString() == candidateConditions[MARCHING_CUBES_RESOLUTION]) {
            "marchingCubesResolutionは正の整数で指定する"
        }
    }

    companion object {
        const val MARCHING_CUBES_RESOLUTION = "marchingCubesResolution"
    }
}

sealed interface GenerationTrialOutcome {
    val elapsedMs: Long

    data class Completed(
        val result: AvailableResult,
        val actualConditions: Map<String, String>,
        override val elapsedMs: Long,
        val storageBytes: Long?
    ) : GenerationTrialOutcome

    data class Failed(override val elapsedMs: Long) : GenerationTrialOutcome

    data class Unconfirmed(val reason: String, override val elapsedMs: Long) : GenerationTrialOutcome
}

fun interface GenerationTrialExecutor {
    fun execute(
        jobId: JobId,
        input: StoredGeneratedInput,
        requestedConditions: Map<String, String>
    ): GenerationTrialOutcome
}

data class QualityComparisonReference(val jobId: String, val path: String)
data class QualityComparisonModel(val name: String, val version: String)
data class QualityComparisonSettings(
    val generatedInputId: String,
    val requestedConditions: Map<String, String>,
    val appliedConditions: Map<String, String>?
)
data class QualityConditionChange(val condition: String, val from: String?, val to: String?)
data class QualityComparisonMeasurements(
    val elapsedMs: Long?,
    val peakVramBytes: Long? = null,
    val storageBytes: Long?,
    val storageScope: String?,
    val implementationBurden: String? = null,
    val operationsBurden: String? = null
)
data class QualityComparisonEvaluation(val subject: String, val criterion: String)
data class QualityObservedDeficiency(val description: String, val stage: String)
data class QualityTrialFrame(val description: String, val setBy: String)
data class QualityComparisonBaseline(
    val input: QualityComparisonReference,
    val mask: QualityComparisonReference?,
    val model: QualityComparisonModel,
    val settings: QualityComparisonSettings,
    val result: QualityComparisonReference
)
data class QualityComparisonTrial(
    val trialId: String,
    val subject: String,
    val subjectChangeReason: String? = null,
    val input: QualityComparisonReference?,
    val mask: QualityComparisonReference? = null,
    val model: QualityComparisonModel,
    val settings: QualityComparisonSettings,
    val changedConditions: List<QualityConditionChange>,
    val result: QualityComparisonReference?,
    val executionStatus: String,
    val statusExplanation: String? = null,
    val effectObservation: String? = null,
    val notReachedReason: String? = null,
    val measurements: QualityComparisonMeasurements
)
data class QualityComparisonRecord(
    val schemaVersion: Int = 1,
    val comparisonId: String,
    val ownerJobId: String,
    val recordedAt: String,
    val evaluation: QualityComparisonEvaluation,
    val observedDeficiency: QualityObservedDeficiency,
    val baseline: QualityComparisonBaseline,
    val trialFrame: QualityTrialFrame,
    val trials: List<QualityComparisonTrial>
)
data class SavedQualityComparison(val path: String, val record: QualityComparisonRecord)

/** 同じ保存済み生成用入力で標準条件と候補条件を一回ずつ実行し、効果の合否は判定しない。 */
class GenerationQualityComparisonService(
    private val jobs: FileSystemJobStore,
    private val executor: GenerationTrialExecutor,
    private val mapper: ObjectMapper = jacksonObjectMapper(),
    private val now: () -> Instant = Instant::now,
    private val nextComparisonId: () -> UUID = UUID::randomUUID
) {
    fun execute(request: GenerationComparisonRequest): SavedQualityComparison {
        val generatedInput = jobs.findGeneratedInput(request.jobId, dev.template.app.storage.GeneratedInputId(request.generatedInputId))
            ?: throw NoSuchElementException("保存済みの生成用入力が見つからない: ${request.generatedInputId}")
        val inputReference = QualityComparisonReference(
            request.jobId.value.toString(),
            "generated-inputs/${request.generatedInputId}/image.png"
        )

        val baselineOutcome = executor.execute(request.jobId, generatedInput.snapshot(), emptyMap())
        val baseline = baselineOutcome as? GenerationTrialOutcome.Completed
            ?: throw IllegalStateException("標準条件の結果を確定できず、比較記録を作成できない")
        require(baseline.result.jobId == request.jobId) { "標準結果が比較対象の所有ジョブに属さない" }
        require(baseline.result.processingKind.value == "generation") { "標準結果が生成処理ではない" }
        val modelName = baseline.actualConditions["model"]
            ?: throw IllegalStateException("標準生成が適用したモデル名を記録していない")
        val model = QualityComparisonModel(modelName, request.modelVersion)
        val candidateOutcome = executor.execute(request.jobId, generatedInput.snapshot(), request.candidateConditions)
        val comparisonId = nextComparisonId().toString()
        val baselineResultReference = QualityComparisonReference(request.jobId.value.toString(), baseline.result.output.value)
        val baselineSettings = QualityComparisonSettings(
            request.generatedInputId.toString(),
            emptyMap(),
            baseline.actualConditions
        )
        val candidateActual = (candidateOutcome as? GenerationTrialOutcome.Completed)?.actualConditions
        val candidateSettings = QualityComparisonSettings(
            request.generatedInputId.toString(),
            request.candidateConditions,
            candidateActual
        )
        val changedNames = ((candidateActual?.let { baseline.actualConditions.keys + it.keys }
            ?: request.candidateConditions.keys))
            .toSortedSet()
            .filter { baseline.actualConditions[it] != candidateActual?.get(it) }
        val changes = changedNames.map { QualityConditionChange(it, baseline.actualConditions[it], candidateActual?.get(it)) }
        val candidateResult = (candidateOutcome as? GenerationTrialOutcome.Completed)?.result
        require(candidateResult == null || candidateResult.jobId == request.jobId) { "候補結果が比較対象の所有ジョブに属さない" }

        val record = QualityComparisonRecord(
            comparisonId = comparisonId,
            ownerJobId = request.jobId.value.toString(),
            recordedAt = now().toString(),
            evaluation = QualityComparisonEvaluation(request.evaluationSubject, request.evaluationCriterion),
            observedDeficiency = QualityObservedDeficiency(request.deficiencyDescription, request.deficiencyStage),
            baseline = QualityComparisonBaseline(
                inputReference,
                mask = null,
                model = model,
                settings = baselineSettings,
                result = baselineResultReference
            ),
            trialFrame = QualityTrialFrame(request.trialFrameDescription, request.trialFrameSetBy),
            trials = listOf(
                QualityComparisonTrial(
                    trialId = "baseline",
                    subject = request.evaluationSubject,
                    input = inputReference,
                    model = model,
                    settings = baselineSettings,
                    changedConditions = emptyList(),
                    result = baselineResultReference,
                    executionStatus = "completed",
                    effectObservation = "基準条件の結果を保存した。品質の合否はこのCLIで判定しない。",
                    measurements = measurements(baseline.elapsedMs, baseline.storageBytes)
                ),
                candidateTrial(
                    request,
                    inputReference,
                    model,
                    candidateSettings,
                    changes,
                    candidateOutcome,
                    candidateResult
                )
            )
        )
        val bytes = try {
            mapper.writeValueAsBytes(record)
        } catch (failure: Exception) {
            throw IllegalStateException("品質比較記録をJSONへ変換できない", failure)
        }
        val path = jobs.saveQualityComparison(request.jobId, comparisonId, bytes)
        return SavedQualityComparison(path, record)
    }

    private fun candidateTrial(
        request: GenerationComparisonRequest,
        input: QualityComparisonReference,
        model: QualityComparisonModel,
        settings: QualityComparisonSettings,
        changes: List<QualityConditionChange>,
        outcome: GenerationTrialOutcome,
        result: AvailableResult?
    ): QualityComparisonTrial = when (outcome) {
        is GenerationTrialOutcome.Completed -> {
            require(result != null) { "完了した候補に結果がない" }
            QualityComparisonTrial(
                trialId = "candidate",
                subject = request.evaluationSubject,
                input = input,
                model = model,
                settings = settings,
                changedConditions = changes,
                result = QualityComparisonReference(request.jobId.value.toString(), result.output.value),
                executionStatus = "completed",
                effectObservation = "候補条件の結果を保存した。品質の合否はこのCLIで判定しない。",
                measurements = measurements(outcome.elapsedMs, outcome.storageBytes)
            )
        }
        is GenerationTrialOutcome.Failed -> QualityComparisonTrial(
            trialId = "candidate",
            subject = request.evaluationSubject,
            input = input,
            model = model,
            settings = settings,
            changedConditions = changes,
            result = null,
            executionStatus = "failed",
            effectObservation = "候補実行が失敗したため、品質効果は判定していない。",
            measurements = measurements(outcome.elapsedMs, null)
        )
        is GenerationTrialOutcome.Unconfirmed -> QualityComparisonTrial(
            trialId = "candidate",
            subject = request.evaluationSubject,
            input = input,
            model = model,
            settings = settings,
            changedConditions = changes,
            result = null,
            executionStatus = "unconfirmed",
            statusExplanation = outcome.reason,
            measurements = measurements(outcome.elapsedMs, null)
        )
    }

    private fun measurements(elapsedMs: Long, storageBytes: Long?) = QualityComparisonMeasurements(
        elapsedMs = elapsedMs,
        storageBytes = storageBytes,
        storageScope = storageBytes?.let { "確定した生成メッシュ結果ファイル一つ" }
    )
}

private fun StoredGeneratedInput.snapshot() = copy(png = png.copyOf())
