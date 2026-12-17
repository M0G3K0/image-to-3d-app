package dev.template.app.storage

import dev.template.app.job.ExecutionId
import dev.template.app.job.ExecutionStatus
import dev.template.app.job.FinalizedOutputReference
import dev.template.app.job.JobExecution
import dev.template.app.job.JobExecutionRepository
import dev.template.app.job.JobId
import dev.template.app.job.JobWriteCoordinator
import dev.template.app.job.RecordExecutionOutcome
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
    private val files: FileSystemResultFiles,
    private val writes: JobWriteCoordinator
) {
    fun execute(executionId: ExecutionId, outputFile: Path): JobExecution {
        val initial = executions.findExecutionById(executionId)
            ?: throw NoSuchElementException("実行が見つからない: $executionId")
        return writes.withJobWriteLock(initial.jobId) {
            val current = executions.findExecutionById(executionId)
                ?: throw NoSuchElementException("実行が見つからない: $executionId")
            check(!current.status.isTerminal) { "終端済みの実行は結果を確定できない: $executionId" }
            val reference = files.finalize(current.jobId, current.id, outputFile)
            // ファイルを先に確定し、その参照と成功状態を一つのメタデータ置換で登録する。
            outcomes.succeed(executionId, reference)
        }
    }
}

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
