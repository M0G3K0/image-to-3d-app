package dev.template.app.desktop

import dev.template.app.worker.WorkerProcess
import dev.template.app.worker.WorkerExecutionWorkspaces
import dev.template.app.worker.WorkerExecutionOutputs
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.GenerationExecutionUseCase
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.StartGenerationExecution
import dev.template.app.job.StartJobExecution
import dev.template.app.preprocessing.DraftMaskCandidateService
import dev.template.app.preprocessing.PrepareStoredJobGenerationInput
import dev.template.app.storage.CurrentVersionPersistenceException
import dev.template.app.storage.FinalizeExecutionResult
import org.springframework.beans.factory.annotation.Value
import org.springframework.boot.ApplicationArguments
import org.springframework.boot.ApplicationRunner
import org.springframework.boot.web.servlet.FilterRegistrationBean
import org.springframework.boot.web.server.servlet.context.ServletWebServerApplicationContext
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration
import org.springframework.context.annotation.Profile
import tools.jackson.databind.ObjectMapper
import java.nio.file.Files
import java.nio.file.Path

@Configuration
@Profile("desktop")
class DesktopAppConfiguration {
    @Bean
    fun localApiProtectionFilter(lifecycle: DesktopAppLifecycle): FilterRegistrationBean<LocalApiProtectionFilter> =
        FilterRegistrationBean(LocalApiProtectionFilter { lifecycle.status()?.backendAddress }).apply {
            addUrlPatterns("/*")
            order = 0
        }

    @Bean
    fun ownedWorkerStarter(
        @Value("\${app.home}") appHome: Path,
        @Value("\${app.worker-python}") python: String,
        @Value("\${app.worker-port}") workerPort: Int
    ): OwnedWorkerStarter = OwnedWorkerStarter {
        check(Files.isRegularFile(appHome.resolve("worker/server.py"))) {
            "配布物に worker/server.py がありません"
        }
        val process = WorkerProcess.start(appHome, python, workerPort)
        object : OwnedWorker {
            override val port: Int = process.port
            override fun stop() = process.stop()
            override fun release() = process.executions.close()
            override fun submitExecution(request: dev.template.app.worker.WorkerExecutionRequest) =
                process.executions.submit(request)
            override fun inquireExecution(executionId: dev.template.app.job.ExecutionId) =
                process.executions.inquire(executionId)
        }
    }

    @Bean
    fun desktopAppLifecycle(starter: OwnedWorkerStarter) = DesktopAppLifecycle(starter)

    @Bean
    fun draftMaskCandidateService(
        root: Path,
        drafts: DraftRepository,
        draftWrites: DraftWriteCoordinator,
        lifecycle: DesktopAppLifecycle,
        mapper: ObjectMapper
    ) = DraftMaskCandidateService(drafts, draftWrites, WorkerExecutionWorkspaces(root), lifecycle, mapper)

    @Bean
    fun generationExecutionUseCase(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        preparedInput: PrepareStoredJobGenerationInput,
        startExecution: StartJobExecution,
        outcomes: RecordExecutionOutcome,
        resultFinalizer: FinalizeExecutionResult,
        root: Path,
        lifecycle: DesktopAppLifecycle,
        writes: JobWriteCoordinator
    ): GenerationExecutionUseCase = StartGenerationExecution(
        jobs = jobs,
        executions = executions,
        prepareInput = preparedInput::execute,
        startExecution = startExecution,
        outcomes = outcomes,
        workspaces = WorkerExecutionWorkspaces(root),
        worker = lifecycle,
        writes = writes
    ) { snapshot, workspace ->
        val outputs = WorkerExecutionOutputs.verify(snapshot, workspace)
        check(outputs.files.size == 1) { "生成成功応答にはメッシュ出力が一つ必要" }
        try {
            resultFinalizer.execute(
                snapshot.executionId,
                outputs.files.single(),
                outputs.outputFormatIdentifier,
                outputs.appliedConditions
            )
        } catch (completedButCurrentSelectionFailed: CurrentVersionPersistenceException) {
            // 出力と成功状態は確定済み。現在位置の保存失敗を生成失敗へ読み替えない。
            completedButCurrentSelectionFailed.completedExecution
        }
    }

    @Bean
    fun desktopStartupRunner(
        lifecycle: DesktopAppLifecycle,
        webContext: ServletWebServerApplicationContext,
        mapper: ObjectMapper
    ) = ApplicationRunner { _: ApplicationArguments ->
        try {
            val server = checkNotNull(webContext.webServer) { "バックエンドのWebサーバーが起動していません" }
            val status = lifecycle.start(server.port)
            // The launcher consumes this line to open the browser at the actual ephemeral port.
            println("APP_READY ${mapper.writeValueAsString(status)}")
        } catch (failure: DesktopStartupException) {
            val detail = generateSequence(failure as Throwable?) { it.cause }
                .mapNotNull { it.message }
                .joinToString("。")
                .takeIf { it.isNotBlank() }
                ?: "原因を特定できません"
            System.err.println("APP_STARTUP_FAILED component=worker reason=$detail")
            throw failure
        }
    }
}
