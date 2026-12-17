package dev.template.app.storage

import dev.template.app.job.CurrentVersionRepository
import dev.template.app.job.GetJobDisplayState
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.RecordExecutionCancellationRequest
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.SelectCurrentVersion
import dev.template.app.job.StartJobExecution
import dev.template.app.preprocessing.PrepareGeneratedInput
import java.nio.file.Path
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration

@Configuration
class JobStorageConfiguration {
    @Bean
    fun appDataRoot(): Path = AppDataDirectory.resolve()

    @Bean
    fun jobWriteCoordinator(root: Path): JobWriteCoordinator = JobFileWriteCoordinator(root)

    @Bean
    fun fileSystemJobStore(root: Path, writes: JobWriteCoordinator): FileSystemJobStore =
        FileSystemJobStore(root, writes)

    @Bean
    fun storageUsageReader(root: Path): StorageUsageReader = FileSystemStorageUsageReader(root)

    @Bean
    fun getStorageUsage(reader: StorageUsageReader) = GetStorageUsage(reader)

    @Bean
    fun prepareGeneratedInput(store: FileSystemJobStore) = PrepareGeneratedInput(store)

    @Bean
    fun fileSystemResultFiles(root: Path): FileSystemResultFiles = FileSystemResultFiles(root)

    @Bean
    fun recordJobInput(jobs: JobRepository, writes: JobWriteCoordinator) = RecordJobInput(jobs, writes = writes)

    @Bean
    fun startJobExecution(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        writes: JobWriteCoordinator
    ) = StartJobExecution(jobs, executions, writes = writes)

    @Bean
    fun recordExecutionOutcome(executions: JobExecutionRepository, writes: JobWriteCoordinator) =
        RecordExecutionOutcome(executions, writes = writes)

    @Bean
    fun recordExecutionCancellationRequest(executions: JobExecutionRepository, writes: JobWriteCoordinator) =
        RecordExecutionCancellationRequest(executions, writes)

    @Bean
    fun finalizeExecutionResult(
        executions: JobExecutionRepository,
        outcomes: RecordExecutionOutcome,
        currentVersions: CurrentVersionRepository,
        files: FileSystemResultFiles,
        writes: JobWriteCoordinator
    ) = FinalizeExecutionResult(executions, outcomes, currentVersions, files, writes)

    @Bean
    fun getJobDisplayState(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        currentVersions: CurrentVersionRepository
    ) = GetJobDisplayState(jobs, executions, currentVersions)

    @Bean
    fun selectCurrentVersion(currentVersions: CurrentVersionRepository) = SelectCurrentVersion(currentVersions)
}
