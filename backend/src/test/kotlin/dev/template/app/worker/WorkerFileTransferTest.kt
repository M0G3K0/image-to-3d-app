package dev.template.app.worker

import dev.template.app.job.ExecutionId
import dev.template.app.job.ProcessingKind
import java.nio.file.Files
import java.nio.file.Path
import java.util.UUID
import org.junit.jupiter.api.io.TempDir
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertContentEquals
import kotlin.test.assertFailsWith

class WorkerFileTransferTest {
    @Test
    fun `保存済み入力のバイトスナップショットを実行領域へ複製する`(@TempDir root: Path) {
        val executionId = ExecutionId(UUID.randomUUID())
        val source = byteArrayOf(1, 2, 3, 4)

        val workspace = WorkerExecutionWorkspaces(root).createFromBytes(
            executionId,
            mapOf("generatedImage" to source)
        )
        source[0] = 9

        assertEquals("inputs/generatedImage", workspace.inputReferences.getValue("generatedImage"))
        assertContentEquals(byteArrayOf(1, 2, 3, 4), Files.readAllBytes(workspace.directory.resolve("inputs/generatedImage")))
    }

    @Test
    fun `入力を実行別作業領域へ複製し既存領域を再利用しない`(@TempDir root: Path) {
        val input = root.resolve("generated-image.png")
        Files.write(input, byteArrayOf(1, 2, 3))
        val firstId = ExecutionId(UUID.randomUUID())
        val secondId = ExecutionId(UUID.randomUUID())
        val manager = WorkerExecutionWorkspaces(root)

        val first = manager.create(firstId, mapOf("generatedImage" to input))
        val second = manager.create(secondId, mapOf("generatedImage" to input))

        assertEquals("inputs/generatedImage.png", first.inputReferences.getValue("generatedImage"))
        assertEquals(byteArrayOf(1, 2, 3).toList(), Files.readAllBytes(first.directory.resolve("inputs/generatedImage.png")).toList())
        assertEquals("inputs/generatedImage.png", second.inputReferences.getValue("generatedImage"))
        assertEquals(first.directory.resolve("inputs/generatedImage.png").toAbsolutePath(), first.directory.resolve(first.inputReferences.getValue("generatedImage")).toAbsolutePath())
        assertFailsWith<IllegalStateException> { manager.create(firstId, mapOf("generatedImage" to input)) }

        val request = first.request(ProcessingKind("generation"))
        assertEquals(first.directory, request.workspaceDirectory)
        assertEquals(first.inputReferences, request.inputReferences)
    }

    @Test
    fun `成功状態の実行から許可領域内の完成ファイルだけを検証する`(@TempDir root: Path) {
        val executionId = ExecutionId(UUID.randomUUID())
        val workspace = WorkerExecutionWorkspaces(root).create(executionId, emptyMap())
        val output = workspace.directory.resolve("outputs/result.mesh")
        Files.write(output, byteArrayOf(7, 8, 9))
        val snapshot = WorkerExecutionSnapshot(
            executionId,
            WorkerExecutionState.SUCCEEDED,
            outputReferences = listOf("outputs/result.mesh")
        )

        val verified = WorkerExecutionOutputs.verify(snapshot, workspace)

        assertEquals(listOf(output.toAbsolutePath().normalize()), verified.files)
    }

    @Test
    fun `実行中または失敗した出力は確定境界へ渡さない`(@TempDir root: Path) {
        val executionId = ExecutionId(UUID.randomUUID())
        val workspace = WorkerExecutionWorkspaces(root).create(executionId, emptyMap())
        Files.write(workspace.directory.resolve("outputs/result.mesh"), byteArrayOf(1))

        assertFailsWith<IllegalStateException> {
            WorkerExecutionOutputs.verify(
                WorkerExecutionSnapshot(executionId, WorkerExecutionState.RUNNING, listOf("outputs/result.mesh")),
                workspace
            )
        }
        assertFailsWith<IllegalStateException> {
            WorkerExecutionOutputs.verify(
                WorkerExecutionSnapshot(executionId, WorkerExecutionState.FAILED, listOf("outputs/result.mesh")),
                workspace
            )
        }
        assertFailsWith<IllegalStateException> {
            WorkerExecutionOutputs.verify(
                WorkerExecutionSnapshot(executionId, WorkerExecutionState.SUCCEEDED),
                workspace
            )
        }
    }

    @Test
    fun `返却パスの範囲外・一時ファイル・シンボリックリンクを拒否する`(@TempDir root: Path) {
        val executionId = ExecutionId(UUID.randomUUID())
        val workspace = WorkerExecutionWorkspaces(root).create(executionId, emptyMap())
        val external = root.resolve("external.mesh")
        Files.createFile(external)
        Files.write(external, byteArrayOf(1))
        val snapshots = listOf(
            listOf("../outside.mesh"),
            listOf("inputs/not-an-output.mesh"),
            listOf("outputs/.pending-output.mesh")
        )
        snapshots.forEach { references ->
            assertFailsWith<IllegalStateException> {
                WorkerExecutionOutputs.verify(
                    WorkerExecutionSnapshot(executionId, WorkerExecutionState.SUCCEEDED, references),
                    workspace
                )
            }
        }
        val link = workspace.directory.resolve("outputs/link.mesh")
        Files.createSymbolicLink(link, external)
        assertFailsWith<IllegalStateException> {
            WorkerExecutionOutputs.verify(
                WorkerExecutionSnapshot(executionId, WorkerExecutionState.SUCCEEDED, listOf("outputs/link.mesh")),
                workspace
            )
        }
    }
}
