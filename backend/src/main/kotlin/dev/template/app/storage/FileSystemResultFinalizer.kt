package dev.template.app.storage

import dev.template.app.job.CurrentVersionRepository
import dev.template.app.job.ExecutionId
import dev.template.app.job.FinalizedOutputReference
import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobId
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.RecordExecutionOutcome
import dev.template.app.job.ResultId
import java.io.IOException
import java.nio.channels.FileChannel
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.nio.file.StandardOpenOption.WRITE
import java.util.UUID

/** 作業領域からジョブ管理領域へ出力を確定してから、成功結果のメタデータを登録する。 */
class FinalizeExecutionResult(
    private val executions: JobExecutionRepository,
    private val outcomes: RecordExecutionOutcome,
    private val currentVersions: CurrentVersionRepository,
    private val files: FileSystemResultFiles,
    private val writes: JobWriteCoordinator
) {
    fun execute(
        executionId: ExecutionId,
        outputFile: Path,
        outputFormatIdentifier: String? = null,
        appliedConditions: Map<String, String> = emptyMap()
    ): JobExecution {
        val initial = executions.findExecutionById(executionId)
            ?: throw NoSuchElementException("実行が見つからない: $executionId")
        return writes.withJobWriteLock(initial.jobId) {
            val current = executions.findExecutionById(executionId)
                ?: throw NoSuchElementException("実行が見つからない: $executionId")
            check(!current.status.isTerminal) { "終端済みの実行は結果を確定できない: $executionId" }
            // 同じジョブの排他区間内で完了直前の現在位置を読む。処理開始後の版選択を奪わない。
            val shouldSelectResult = currentVersions.findCurrentVersionByJobId(current.jobId) == current.inputVersionId
            val reference = files.finalize(current.jobId, current.id, outputFile)
            // ファイルを先に確定し、その参照と成功状態を一つのメタデータ置換で登録する。
            val completed = outcomes.succeed(
                executionId,
                reference,
                outputFormatIdentifier,
                appliedConditions
            )
            if (shouldSelectResult) {
                val completedVersionId = checkNotNull(completed.resultId)
                try {
                    // 処理結果は成功済みとして保ち、現在位置だけの保存失敗を呼び出し側に区別して返す。
                    currentVersions.selectCurrentVersion(current.jobId, completedVersionId)
                } catch (failure: IOException) {
                    throw CurrentVersionPersistenceException(completed, completedVersionId, failure)
                }
            }
            completed
        }
    }
}

/** 処理結果は確定したが、完了時の現在位置を保存できなかったことを示す。 */
class CurrentVersionPersistenceException(
    val completedExecution: JobExecution,
    val selectedVersionId: ResultId,
    cause: IOException
) : IOException("実行結果は確定したが現在版の選択記録を保存できない: ${completedExecution.id}", cause)

/** 結果ファイルを一時領域へ完全に書き、同じジョブのresults内で確定する。 */
class FileSystemResultFiles(private val root: Path) {
    private val normalizedRoot = root.toAbsolutePath().normalize()

    fun finalize(jobId: JobId, executionId: ExecutionId, source: Path): FinalizedOutputReference {
        require(Files.isRegularFile(source)) { "結果の作業ファイルがない、または通常ファイルではない: $source" }
        val jobsDirectory = normalizedRoot.resolve("jobs")
        val jobDirectory = jobsDirectory.resolve(jobId.value.toString())
        val resultsDirectory = jobDirectory.resolve("results")
        if (listOf(jobsDirectory, jobDirectory, resultsDirectory).any(Files::isSymbolicLink)) {
            throw IOException("結果保存先の親フォルダがシンボリックリンクのため保存を中止した")
        }
        Files.createDirectories(resultsDirectory)

        val temporary = Files.createTempFile(resultsDirectory, ".${executionId.value}.", ".pending")
        val resultName = UUID.randomUUID().toString()
        val destination = resultsDirectory.resolve(resultName)
        try {
            Files.copy(source, temporary, REPLACE_EXISTING)
            FileChannel.open(temporary, WRITE).use { it.force(true) }
            try {
                // 一時ファイルと確定ファイルは同じディレクトリに置き、非対応環境では登録を進めない。
                Files.move(temporary, destination, ATOMIC_MOVE)
            } catch (unsupported: AtomicMoveNotSupportedException) {
                throw IOException("原子的な結果ファイル確定を利用できないため登録を中止した", unsupported)
            }
        } finally {
            // コピーに失敗したときに限り、自分が作った未確定ファイルだけを片付ける。
            Files.deleteIfExists(temporary)
        }
        return FinalizedOutputReference("results/$resultName")
    }
}
