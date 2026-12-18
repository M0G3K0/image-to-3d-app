package dev.template.app.quality

import dev.template.app.job.JobId
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.worker.WorkerProcess
import java.nio.file.Files
import java.nio.file.Path
import java.time.Duration
import java.util.UUID
import org.springframework.boot.ApplicationRunner
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration
import org.springframework.core.env.Environment
import tools.jackson.databind.ObjectMapper

data class GenerationComparisonCliConfig(
    val jobId: String,
    val generatedInputId: String,
    val modelVersion: String,
    val evaluationSubject: String,
    val evaluationCriterion: String,
    val deficiencyDescription: String,
    val deficiencyStage: String,
    val trialFrameDescription: String,
    val trialFrameSetBy: String,
    val candidateConditions: Map<String, String>,
    val workerDirectory: String,
    val pythonExecutable: String = "python3",
    val maximumWaitSeconds: Long = 1800
) {
    fun toRequest(): GenerationComparisonRequest = GenerationComparisonRequest(
        jobId = JobId(UUID.fromString(jobId)),
        generatedInputId = UUID.fromString(generatedInputId),
        modelVersion = modelVersion,
        evaluationSubject = evaluationSubject,
        evaluationCriterion = evaluationCriterion,
        deficiencyDescription = deficiencyDescription,
        deficiencyStage = deficiencyStage,
        trialFrameDescription = trialFrameDescription,
        trialFrameSetBy = trialFrameSetBy,
        candidateConditions = candidateConditions
    )

    fun validatedWorkerDirectory(): Path {
        require(pythonExecutable.isNotBlank()) { "Python実行ファイルを指定する" }
        require(maximumWaitSeconds > 0) { "最大待機時間は正でなければならない" }
        val configuredDirectory = Path.of(workerDirectory)
        require(configuredDirectory.isAbsolute) { "workerDirectoryは絶対パスで指定する" }
        val directory = configuredDirectory.normalize()
        require(Files.isDirectory(directory) && !Files.isSymbolicLink(directory)) {
            "workerDirectoryは通常のフォルダを指定する"
        }
        return directory
    }
}

/** `--spring.main.web-application-type=none --app.quality-comparison.config=<JSON>` で起動する評価用CLI。 */
@Configuration
class GenerationComparisonCliConfiguration {
    @Bean
    @ConditionalOnProperty("app.quality-comparison.config")
    fun generationComparisonCliRunner(
        environment: Environment,
        root: Path,
        store: FileSystemJobStore,
        start: StartJobExecution,
        outcomes: RecordExecutionOutcome,
        finalizer: FinalizeExecutionResult,
        mapper: ObjectMapper
    ): ApplicationRunner = ApplicationRunner { _ ->
        val configPath = Path.of(environment.getRequiredProperty("app.quality-comparison.config")).toAbsolutePath().normalize()
        require(Files.isRegularFile(configPath) && !Files.isSymbolicLink(configPath)) {
            "比較CLI設定は通常ファイルで指定する"
        }
        val config = mapper.readValue(Files.readAllBytes(configPath), GenerationComparisonCliConfig::class.java)
        val request = config.toRequest()
        val workerDirectory = config.validatedWorkerDirectory()
        val worker = WorkerProcess.start(workerDirectory, config.pythonExecutable)
        try {
            val executor = WorkerGenerationTrialExecutor(
                jobs = store,
                appDataRoot = root,
                start = start,
                outcomes = outcomes,
                finalizeResult = finalizer,
                worker = worker.executions,
                maximumWait = Duration.ofSeconds(config.maximumWaitSeconds)
            )
            val saved = GenerationQualityComparisonService(store, executor, mapper).execute(request)
            println(mapper.writeValueAsString(mapOf("comparisonId" to saved.record.comparisonId, "path" to saved.path)))
        } finally {
            worker.close()
        }
    }
}
