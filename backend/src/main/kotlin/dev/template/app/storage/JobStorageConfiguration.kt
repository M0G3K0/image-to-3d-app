package dev.template.app.storage

import dev.template.app.job.CurrentVersionRepository
import dev.template.app.job.ConfirmDraftMask
import dev.template.app.job.CreateReeditDraft
import dev.template.app.job.DraftRepository
import dev.template.app.job.DraftWriteCoordinator
import dev.template.app.job.DiscardUnstartedJob
import dev.template.app.job.GetJobDisplayState
import dev.template.app.job.GetJobList
import dev.template.app.job.GetCurrentMeshVersion
import dev.template.app.job.GetMeshVersion
import dev.template.app.job.FinalizedResultReader
import dev.template.app.job.ExportSelectedVersionAsObj
import dev.template.app.mesh.GeometryOnlyObjExporter
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobDeletionRepository
import dev.template.app.job.DeleteJob
import dev.template.app.job.JobInputAssetRepository
import dev.template.app.job.JobListRepository
import dev.template.app.job.JobRepository
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.MeshVersionUndoRedo
import dev.template.app.job.RecordExecutionCancellationRequest
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.RecordJobInput
import dev.template.app.job.ReconcileSavedStateOnStartup
import dev.template.app.job.SelectCurrentVersion
import dev.template.app.job.StartJobExecution
import dev.template.app.job.WorkerExecutionInquiry
import dev.template.app.job.WorkerExecutionStatusReader
import dev.template.app.preprocessing.PrepareGeneratedInput
import dev.template.app.preprocessing.PrepareStoredJobGenerationInput
import dev.template.app.worker.FinalizeAlignedMeshResult
import dev.template.app.worker.FinalizeManualMeshAdjustmentResult
import dev.template.app.worker.FinalizePolygonReductionResult
import dev.template.app.worker.FinalizeSmoothShadingResult
import java.nio.file.Path
import org.slf4j.LoggerFactory
import org.springframework.boot.ApplicationRunner
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration

@Configuration
class JobStorageConfiguration {
    private val logger = LoggerFactory.getLogger(JobStorageConfiguration::class.java)

    @Bean
    fun appDataRoot(): Path = AppDataDirectory.resolve()

    @Bean
    fun jobWriteCoordinator(root: Path): JobWriteCoordinator = JobFileWriteCoordinator(root)

    @Bean
    fun draftWriteCoordinator(root: Path): DraftWriteCoordinator = DraftFileWriteCoordinator(root)

    @Bean
    fun fileSystemJobStore(
        root: Path,
        writes: JobWriteCoordinator,
        draftWrites: DraftWriteCoordinator
    ): FileSystemJobStore = FileSystemJobStore(root, writes, draftWrites = draftWrites)

    @Bean
    fun jobInputAssetRepository(root: Path, jobs: JobRepository, writes: JobWriteCoordinator): JobInputAssetRepository =
        FileSystemJobInputAssetStore(root, jobs, writes)

    @Bean
    fun draftRepository(
        root: Path,
        jobs: JobRepository,
        jobInputAssets: JobInputAssetRepository,
        writes: DraftWriteCoordinator
    ): DraftRepository = FileSystemDraftStore(root, jobs, jobInputAssets, writes)

    @Bean
    fun storageUsageReader(root: Path): StorageUsageReader = FileSystemStorageUsageReader(root)

    @Bean
    fun getStorageUsage(reader: StorageUsageReader) = GetStorageUsage(reader)

    @Bean
    fun deleteJob(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        deletion: JobDeletionRepository,
        writes: JobWriteCoordinator
    ) = DeleteJob(jobs, executions, deletion, writes)

    @Bean
    fun prepareGeneratedInput(store: FileSystemJobStore) = PrepareGeneratedInput(store)

    @Bean
    fun prepareStoredJobGenerationInput(
        jobs: JobRepository,
        assets: JobInputAssetRepository,
        prepare: PrepareGeneratedInput,
        store: FileSystemJobStore
    ) = PrepareStoredJobGenerationInput(jobs, assets, prepare, store)

    @Bean
    fun fileSystemResultFiles(root: Path): FileSystemResultFiles = FileSystemResultFiles(root)

    @Bean
    fun recordJobInput(jobs: JobRepository, writes: JobWriteCoordinator) = RecordJobInput(jobs, writes = writes)

    @Bean
    fun confirmDraftMask(
        drafts: DraftRepository,
        recordJobInput: RecordJobInput,
        inputAssets: JobInputAssetRepository,
        jobs: JobRepository,
        discardUnstartedJob: DiscardUnstartedJob,
        draftWrites: DraftWriteCoordinator
    ) = ConfirmDraftMask(drafts, recordJobInput, inputAssets, jobs, discardUnstartedJob, draftWrites)

    @Bean
    fun createReeditDraft(
        drafts: DraftRepository,
        writes: JobWriteCoordinator,
        displayState: GetJobDisplayState
    ) = CreateReeditDraft(drafts, writes) { jobId -> displayState.execute(jobId) }

    @Bean
    fun startJobExecution(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        writes: JobWriteCoordinator,
        meshVersionUndoRedo: MeshVersionUndoRedo
    ) = StartJobExecution(jobs, executions, writes = writes, meshVersionUndoRedo = meshVersionUndoRedo)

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
    fun finalizeAlignedMeshResult(
        executions: JobExecutionRepository,
        resultFinalizer: FinalizeExecutionResult
    ) = FinalizeAlignedMeshResult(executions, resultFinalizer)

    @Bean
    fun finalizeManualMeshAdjustmentResult(
        executions: JobExecutionRepository,
        resultFinalizer: FinalizeExecutionResult
    ) = FinalizeManualMeshAdjustmentResult(executions, resultFinalizer)

    @Bean
    fun finalizePolygonReductionResult(
        executions: JobExecutionRepository,
        resultFinalizer: FinalizeExecutionResult
    ) = FinalizePolygonReductionResult(executions, resultFinalizer)

    @Bean
    fun finalizeSmoothShadingResult(
        executions: JobExecutionRepository,
        resultFinalizer: FinalizeExecutionResult,
        outcomes: RecordExecutionOutcome
    ) = FinalizeSmoothShadingResult(executions, resultFinalizer, outcomes)

    @Bean
    fun geometryOnlyObjExporter() = GeometryOnlyObjExporter()

    @Bean
    fun exportSelectedVersionAsObj(
        results: FinalizedResultReader,
        exporter: GeometryOnlyObjExporter,
        writes: JobWriteCoordinator
    ) = ExportSelectedVersionAsObj(results, exporter, writes)

    @Bean
    fun getMeshVersion(results: FinalizedResultReader) = GetMeshVersion(results)

    @Bean
    fun getCurrentMeshVersion(jobs: JobRepository, currentVersions: CurrentVersionRepository) =
        GetCurrentMeshVersion(jobs, currentVersions)

    @Bean
    fun getJobDisplayState(
        jobs: JobRepository,
        executions: JobExecutionRepository,
        currentVersions: CurrentVersionRepository
    ) = GetJobDisplayState(jobs, executions, currentVersions)

    @Bean
    fun getJobList(jobs: JobListRepository, displayState: GetJobDisplayState) =
        GetJobList(jobs, displayState)

    @Bean
    fun meshVersionUndoRedo(
        currentVersions: CurrentVersionRepository,
        executions: JobExecutionRepository,
        writes: JobWriteCoordinator
    ) = MeshVersionUndoRedo(currentVersions, executions, writes)

    @Bean
    fun selectCurrentVersion(
        currentVersions: CurrentVersionRepository,
        meshVersionUndoRedo: MeshVersionUndoRedo,
        writes: JobWriteCoordinator
    ) = SelectCurrentVersion(currentVersions, meshVersionUndoRedo, writes)

    /** 実ワーカー照会は後続範囲。接続先がない間は停止・生存を推測せず確認不能にする。 */
    @Bean
    @ConditionalOnMissingBean(WorkerExecutionStatusReader::class)
    fun workerExecutionStatusReader(): WorkerExecutionStatusReader =
        WorkerExecutionStatusReader { WorkerExecutionInquiry.CONFIRMATION_UNKNOWN }

    @Bean
    fun reconcileSavedStateOnStartup(
        store: FileSystemJobStore,
        workerStatus: WorkerExecutionStatusReader,
        writes: JobWriteCoordinator
    ) = ReconcileSavedStateOnStartup(store, store, workerStatus, writes)

    @Bean
    fun startupReconciliationRunner(reconciliation: ReconcileSavedStateOnStartup): ApplicationRunner =
        ApplicationRunner { _ ->
            val report = reconciliation.execute()
            val counts = report.executions.groupingBy { it.inquiry }.eachCount()
            logger.info(
                "起動時の保存状態照合を完了: 読取可能なジョブ={}, 保留項目={}, 実行照会={}",
                report.readableJobCount,
                report.findings.groupingBy { it::class.simpleName }.eachCount(),
                counts
            )
        }
}
