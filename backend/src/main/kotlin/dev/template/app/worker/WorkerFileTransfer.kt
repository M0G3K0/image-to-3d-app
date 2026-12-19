package dev.template.app.worker

import dev.template.app.job.ExecutionId
import dev.template.app.job.ProcessingKind
import java.io.IOException
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.nio.file.attribute.BasicFileAttributes
import java.nio.file.SimpleFileVisitor

/** アプリ管理領域の下に、実行IDごとに一度だけ作るワーカー作業領域。 */
class WorkerExecutionWorkspaces(private val appDataRoot: Path) {
    private val normalizedAppDataRoot = appDataRoot.toAbsolutePath().normalize()
    private val workspacesRoot = normalizedAppDataRoot.resolve("workspaces")

    fun create(executionId: ExecutionId, inputFiles: Map<String, Path>): WorkerExecutionWorkspace =
        createInternal(inputFiles.mapValues { (_, source) ->
            val normalized = source.toAbsolutePath().normalize()
            require(Files.isRegularFile(normalized, NOFOLLOW_LINKS)) {
                "ワーカー入力はシンボリックリンクでない通常ファイルに限る: $source"
            }
            WorkspaceInput(
                extension = normalized.fileName.toString().substringAfterLast('.', "")
                    .takeIf { INPUT_EXTENSION.matches(it) },
                copyTo = { destination -> Files.copy(normalized, destination) }
            )
        }, executionId)

    /** 保存済み入力の読取スナップショットを、同じ内容のまま実行領域へ複製する。 */
    fun createFromBytes(executionId: ExecutionId, inputFiles: Map<String, ByteArray>): WorkerExecutionWorkspace =
        createInternal(inputFiles.mapValues { (_, bytes) ->
            val snapshot = bytes.copyOf()
            WorkspaceInput(extension = null) { destination ->
                Files.write(destination, snapshot, java.nio.file.StandardOpenOption.CREATE_NEW, java.nio.file.StandardOpenOption.WRITE)
            }
        }, executionId)

    /** 受付済み実行の同じ作業領域を再照会後の出力検証に使う。作業領域は作り直さない。 */
    fun openExisting(executionId: ExecutionId): WorkerExecutionWorkspace? {
        val directory = workspacesRoot.resolve(executionId.value.toString()).normalize()
        if (directory.parent != workspacesRoot) throw IOException("実行作業領域の範囲が不正")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) return null
        if (
            Files.isSymbolicLink(normalizedAppDataRoot) ||
            Files.isSymbolicLink(workspacesRoot) ||
            Files.isSymbolicLink(directory)
        ) throw IOException("実行作業領域にシンボリックリンクがある")
        if (!Files.isDirectory(directory, NOFOLLOW_LINKS)) throw IOException("実行作業領域が通常のフォルダではない")
        val inputs = directory.resolve("inputs")
        val outputs = directory.resolve("outputs")
        if (
            Files.isSymbolicLink(inputs) || Files.isSymbolicLink(outputs) ||
            !Files.isDirectory(inputs, NOFOLLOW_LINKS) || !Files.isDirectory(outputs, NOFOLLOW_LINKS)
        ) throw IOException("実行作業領域のinputs/またはoutputs/が読めない")
        return WorkerExecutionWorkspace(executionId, directory, emptyMap(), workspacesRoot)
    }

    /** ワーカーへ未送信の作業領域だけを破棄する。呼び出し側が未送信を確認していること。 */
    fun discardUnsubmitted(executionId: ExecutionId) {
        val directory = workspacesRoot.resolve(executionId.value.toString()).normalize()
        if (directory.parent != workspacesRoot) throw IOException("実行作業領域の範囲が不正")
        if (!Files.exists(directory, NOFOLLOW_LINKS)) return
        if (
            Files.isSymbolicLink(normalizedAppDataRoot) ||
            Files.isSymbolicLink(workspacesRoot) ||
            Files.isSymbolicLink(directory)
        ) throw IOException("実行作業領域にシンボリックリンクがある")
        deleteOwnedDirectory(directory)
    }

    private fun createInternal(inputFiles: Map<String, WorkspaceInput>, executionId: ExecutionId): WorkerExecutionWorkspace {
        require(inputFiles.keys.all(INPUT_NAME::matches)) { "入力名は1階層の安全な識別子に限る" }
        if (Files.isSymbolicLink(normalizedAppDataRoot) || Files.isSymbolicLink(workspacesRoot)) {
            throw IOException("ワーカー作業領域の親フォルダがシンボリックリンクのため作成を中止した")
        }
        Files.createDirectories(workspacesRoot)
        val directory = workspacesRoot.resolve(executionId.value.toString()).normalize()
        check(directory.parent == workspacesRoot && !Files.exists(directory, NOFOLLOW_LINKS)) {
            "実行別ワーカー作業領域は新規作成できない: $executionId"
        }

        try {
            Files.createDirectory(directory)
            val inputsDirectory = Files.createDirectory(directory.resolve("inputs"))
            Files.createDirectory(directory.resolve("outputs"))
            val references = inputFiles.mapValues { (name, source) ->
                val suffix = source.extension
                    ?.let { ".$it" }
                    .orEmpty()
                val fileName = "$name$suffix"
                source.copyTo(inputsDirectory.resolve(fileName))
                "inputs/$fileName"
            }
            return WorkerExecutionWorkspace(executionId, directory, references, workspacesRoot)
        } catch (failure: Exception) {
            deleteOwnedDirectory(directory)
            throw failure
        }
    }

    private fun deleteOwnedDirectory(directory: Path) {
        if (!Files.exists(directory, NOFOLLOW_LINKS) || Files.isSymbolicLink(directory)) return
        Files.walkFileTree(directory, object : SimpleFileVisitor<Path>() {
            override fun visitFile(file: Path, attrs: BasicFileAttributes): FileVisitResult {
                Files.deleteIfExists(file)
                return FileVisitResult.CONTINUE
            }

            override fun postVisitDirectory(dir: Path, exc: IOException?): FileVisitResult {
                if (exc != null) throw exc
                Files.deleteIfExists(dir)
                return FileVisitResult.CONTINUE
            }
        })
    }

    companion object {
        private val INPUT_NAME = Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
        private val INPUT_EXTENSION = Regex("[A-Za-z0-9]{1,12}")
    }

    private data class WorkspaceInput(val extension: String?, val copyTo: (Path) -> Unit)
}

data class WorkerExecutionWorkspace internal constructor(
    val executionId: ExecutionId,
    val directory: Path,
    val inputReferences: Map<String, String>,
    internal val workspacesRoot: Path
) {
    fun request(
        processingKind: ProcessingKind,
        operationConditions: Map<String, String> = emptyMap()
    ) = WorkerExecutionRequest(
        executionId = executionId,
        processingKind = processingKind,
        inputReferences = inputReferences,
        operationConditions = operationConditions,
        workspaceDirectory = directory
    )
}

/** 成功状態と実在するoutputs内のファイルがそろった場合だけ、確定処理へ渡せる型。 */
data class VerifiedWorkerExecutionOutputs internal constructor(
    val executionId: ExecutionId,
    val files: List<Path>,
    val outputFormatIdentifier: String?,
    val appliedConditions: Map<String, String>
)

object WorkerExecutionOutputs {
    private val outputName = Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

    fun verify(
        snapshot: WorkerExecutionSnapshot,
        workspace: WorkerExecutionWorkspace
    ): VerifiedWorkerExecutionOutputs {
        check(snapshot.executionId == workspace.executionId) { "別の実行の作業領域は検証できない" }
        check(snapshot.state == WorkerExecutionState.SUCCEEDED) { "成功が確認されていない出力は確定できない" }
        check(snapshot.outputReferences.isNotEmpty()) { "成功応答に出力ファイル参照がない" }

        val directory = workspace.directory.toAbsolutePath().normalize()
        val workspacesRoot = workspace.workspacesRoot.toAbsolutePath().normalize()
        check(directory.parent == workspacesRoot && directory.fileName.toString() == snapshot.executionId.value.toString()) {
            "ワーカー出力の作業領域が実行IDの許可範囲にない"
        }
        val outputsDirectory = directory.resolve("outputs")
        check(!Files.isSymbolicLink(workspacesRoot) && !Files.isSymbolicLink(directory) && !Files.isSymbolicLink(outputsDirectory)) {
            "ワーカー出力の作業領域にシンボリックリンクがある"
        }
        check(Files.isDirectory(outputsDirectory, NOFOLLOW_LINKS)) { "ワーカー出力の作業領域がない" }

        val files = snapshot.outputReferences.map { reference ->
            val parts = reference.split('/')
            check(parts.size == 2 && parts[0] == "outputs" && outputName.matches(parts[1]) && !parts[1].endsWith(".pending")) {
                "ワーカー出力参照はoutputs直下のファイルに限る: $reference"
            }
            val file = outputsDirectory.resolve(parts[1]).normalize()
            check(file.parent == outputsDirectory && !Files.isSymbolicLink(file) && Files.isRegularFile(file, NOFOLLOW_LINKS)) {
                "ワーカー出力参照が許可範囲内の通常ファイルではない: $reference"
            }
            file
        }
        check(files.distinct().size == files.size) { "ワーカー出力参照が重複している" }
        return VerifiedWorkerExecutionOutputs(
            snapshot.executionId,
            files,
            snapshot.outputFormatIdentifier,
            snapshot.appliedConditions.toMap()
        )
    }
}
