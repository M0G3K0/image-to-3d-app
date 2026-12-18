package dev.template.app.quality

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ExecutionId
import dev.template.app.job.FinalizedOutputReference
import dev.template.app.job.ImageReference
import dev.template.app.job.JobId
import dev.template.app.job.JobInput
import dev.template.app.job.ProcessingKind
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ResultId
import dev.template.app.job.StartJobExecution
import dev.template.app.storage.CropRectangle
import dev.template.app.storage.FileSystemJobStore
import dev.template.app.storage.FileSystemResultFiles
import dev.template.app.storage.FinalizeExecutionResult
import dev.template.app.storage.GeneratedInputConditions
import dev.template.app.storage.JobFileWriteCoordinator
import dev.template.app.storage.NormalizedRgb
import dev.template.app.worker.WorkerExecutionClient
import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import java.nio.file.Files
import java.nio.file.Path
import java.time.Instant
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertContentEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import org.junit.jupiter.api.io.TempDir
import tools.jackson.module.kotlin.jacksonObjectMapper

class GenerationQualityComparisonServiceTest {
    @Test
    fun `比較の両試行が既存の実行ワーカー結果保存経路を通る`(@TempDir root: Path) {
        val writes = JobFileWriteCoordinator(root)
        val (jobId, inputId, store) = createStoredInput(root, writes)
        val mapper = jacksonObjectMapper()
        val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/executions") { exchange ->
            val requestNode = mapper.readTree(exchange.requestBody.readAllBytes())
            val executionId = requestNode.path("executionId").asString()
            val workspace = Path.of(requestNode.path("workspaceDirectory").asString())
            Files.write(workspace.resolve("outputs/generated-mesh.obj"), "o stub\n".toByteArray())
            val requestedConditions = requestNode.path("operationConditions")
            val resolution = requestedConditions.get("marchingCubesResolution")?.asString() ?: "256"
            val appliedConditions = mapOf("model" to "TripoSR", "marchingCubesResolution" to resolution)
            val response = mapper.writeValueAsBytes(
                mapOf(
                    "executionId" to executionId,
                    "status" to "SUCCEEDED",
                    "outputReferences" to listOf("outputs/generated-mesh.obj"),
                    "outputFormatIdentifier" to "obj",
                    "appliedConditions" to appliedConditions,
                    "failureReason" to null
                )
            )
            exchange.responseHeaders.add("Content-Type", "application/json")
            exchange.sendResponseHeaders(202, response.size.toLong())
            exchange.responseBody.use { it.write(response) }
        }
        server.start()
        val client = WorkerExecutionClient(server.address.port, ByteArray(32) { 7 })
        try {
            val outcomes = RecordExecutionOutcome(store, writes)
            val executor = WorkerGenerationTrialExecutor(
                jobs = store,
                appDataRoot = root,
                start = StartJobExecution(store, store, writes),
                outcomes = outcomes,
                finalizeResult = FinalizeExecutionResult(
                    executions = store,
                    outcomes = outcomes,
                    currentVersions = store,
                    files = FileSystemResultFiles(root),
                    writes = writes
                ),
                worker = client
            )

            val saved = GenerationQualityComparisonService(store, executor, mapper).execute(request(jobId, inputId))

            assertEquals(2, store.findAvailableResultsByJobId(jobId).size)
            assertEquals(2, store.findExecutionsByJobId(jobId).count { it.processingKind.value == "generation" })
            assertEquals("256", saved.record.trials[0].settings.appliedConditions?.get("marchingCubesResolution"))
            assertEquals("128", saved.record.trials[1].settings.appliedConditions?.get("marchingCubesResolution"))
            assertContentEquals(
                "o stub\n".toByteArray(),
                Files.readAllBytes(root.resolve("jobs/${jobId.value}/${saved.record.trials[0].result!!.path}"))
            )
            assertContentEquals(
                "o stub\n".toByteArray(),
                Files.readAllBytes(root.resolve("jobs/${jobId.value}/${saved.record.trials[1].result!!.path}"))
            )
        } finally {
            client.close()
            server.stop(0)
        }
    }

    @Test
    fun `標準と候補が同じ保存済みPNGを使い実適用条件差分を記録する`(@TempDir root: Path) {
        val (jobId, inputId, store) = createStoredInput(root)
        val calls = mutableListOf<Triple<JobId, ByteArray, Map<String, String>>>()
        val executor = GenerationTrialExecutor { id, input, conditions ->
            calls += Triple(id, input.png.copyOf(), conditions.toMap())
            val candidate = conditions.isNotEmpty()
            GenerationTrialOutcome.Completed(
                result = result(id, candidate, conditions),
                actualConditions = if (candidate) mapOf("model" to "TripoSR", "marchingCubesResolution" to "128")
                    else mapOf("model" to "TripoSR", "marchingCubesResolution" to "256"),
                elapsedMs = if (candidate) 120 else 150,
                storageBytes = if (candidate) 220 else 240
            )
        }
        val service = GenerationQualityComparisonService(
            store,
            executor,
            now = { Instant.parse("2026-12-18T12:00:00Z") },
            nextComparisonId = { UUID.fromString("00000000-0000-0000-0000-000000000141") }
        )

        val saved = service.execute(request(jobId, inputId))

        assertEquals(listOf(emptyMap(), mapOf("marchingCubesResolution" to "128")), calls.map { it.third })
        assertEquals(listOf(jobId, jobId), calls.map { it.first })
        assertEquals(calls[0].second.toList(), calls[1].second.toList())
        assertEquals("quality-comparisons/00000000-0000-0000-0000-000000000141.json", saved.path)
        assertEquals(emptyList(), saved.record.trials[0].changedConditions)
        assertEquals(listOf(QualityConditionChange("marchingCubesResolution", "256", "128")), saved.record.trials[1].changedConditions)
        assertEquals("TripoSR", saved.record.baseline.model.name)
        assertEquals(mapOf("model" to "TripoSR", "marchingCubesResolution" to "128"), saved.record.trials[1].settings.appliedConditions)
        assertEquals("generated-inputs/$inputId/image.png", saved.record.trials[0].input?.path)
        assertEquals(saved.record.trials[0].input, saved.record.trials[1].input)
        val persisted = assertNotNull(store.findQualityComparison(jobId, saved.record.comparisonId))
        val node = jacksonObjectMapper().readTree(persisted)
        assertEquals(1, node.path("schemaVersion").asInt())
        assertEquals(2, node.path("trials").size())
        assertEquals("completed", node.path("trials")[1].path("executionStatus").asString())
        assertEquals(120, node.path("trials")[1].path("measurements").path("elapsedMs").asInt())
        assertEquals(true, node.path("trials")[1].path("measurements").path("peakVramBytes").isNull)
    }

    @Test
    fun `未確認候補は適用条件と結果を推測せず理由つきで記録する`(@TempDir root: Path) {
        val (jobId, inputId, store) = createStoredInput(root)
        var run = 0
        val executor = GenerationTrialExecutor { id, _, conditions ->
            run++
            if (run == 1) {
                GenerationTrialOutcome.Completed(
                    result(id, false, conditions),
                    mapOf("model" to "TripoSR", "marchingCubesResolution" to "256"),
                    100,
                    200
                )
            } else GenerationTrialOutcome.Unconfirmed("実行状態を照会できない", 70)
        }

        val record = GenerationQualityComparisonService(store, executor).execute(request(jobId, inputId)).record
        val candidate = record.trials.last()

        assertEquals("unconfirmed", candidate.executionStatus)
        assertEquals("実行状態を照会できない", candidate.statusExplanation)
        assertEquals(null, candidate.effectObservation)
        assertEquals(null, candidate.result)
        assertEquals(null, candidate.settings.appliedConditions)
        assertEquals(listOf(QualityConditionChange("marchingCubesResolution", "256", null)), candidate.changedConditions)
        assertEquals(null, candidate.measurements.peakVramBytes)
        assertEquals(null, candidate.measurements.storageBytes)
    }

    @Test
    fun `標準結果が確定しない場合は候補との比較記録を作らない`(@TempDir root: Path) {
        val (jobId, inputId, store) = createStoredInput(root)
        val executor = GenerationTrialExecutor { _, _, _ -> GenerationTrialOutcome.Failed(50) }

        assertFailsWith<IllegalStateException> {
            GenerationQualityComparisonService(store, executor).execute(request(jobId, inputId))
        }
        assertEquals(false, java.nio.file.Files.exists(root.resolve("jobs/${jobId.value}/quality-comparisons")))
    }

    private fun createStoredInput(
        root: Path,
        writes: JobFileWriteCoordinator = JobFileWriteCoordinator(root)
    ): Triple<JobId, UUID, FileSystemJobStore> {
        val store = FileSystemJobStore(root, writes)
        val jobId = JobId(UUID.randomUUID())
        RecordJobInput(store, writes) { jobId }.execute(
            JobInput(ImageReference("images/source.png"), ConfirmedMaskReference("masks/confirmed-1"), null)
        )
        val inputId = store.registerGeneratedInput(
            jobId,
            pngBytes(),
            GeneratedInputConditions(
                ImageReference("images/source.png"), ConfirmedMaskReference("masks/confirmed-1"),
                CropRectangle(0, 0, 4, 4), 5, 5, "mask-image-v1", NormalizedRgb(0.5, 0.5, 0.5), 0.85,
                "source-alpha-times-mask-coverage"
            )
        ).value
        return Triple(jobId, inputId, store)
    }

    private fun request(jobId: JobId, inputId: UUID) = GenerationComparisonRequest(
        jobId = jobId,
        generatedInputId = inputId,
        modelVersion = "local-model-version-1",
        evaluationSubject = "same generated image",
        evaluationCriterion = "visual shape review",
        deficiencyDescription = "thin details disappear",
        deficiencyStage = "generation",
        trialFrameDescription = "one baseline and one candidate on one saved input",
        trialFrameSetBy = "progress manager",
        candidateConditions = mapOf("marchingCubesResolution" to "128")
    )

    private fun result(jobId: JobId, candidate: Boolean, requested: Map<String, String>) =
        dev.template.app.job.AvailableResult(
            id = ResultId(UUID.randomUUID()),
            jobId = jobId,
            executionId = ExecutionId(UUID.randomUUID()),
            output = FinalizedOutputReference("results/${if (candidate) "candidate" else "baseline"}"),
            inputVersionId = null,
            processingKind = ProcessingKind("generation"),
            operationConditions = requested,
            outputFormatIdentifier = "obj",
            appliedConditions = if (candidate) mapOf("model" to "TripoSR", "marchingCubesResolution" to "128")
                else mapOf("model" to "TripoSR", "marchingCubesResolution" to "256")
        )

    private fun pngBytes() = java.util.Base64.getDecoder().decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/7u0AAAAASUVORK5CYII="
    )
}
