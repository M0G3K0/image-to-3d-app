package dev.template.app.desktop

import dev.template.app.worker.WorkerStopResult
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull

class DesktopAppLifecycleTest {
    @Test
    fun `起動したバックエンドと所有ワーカーの実際の接続先を返す`() {
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter { FakeWorker(43127, { WorkerStopResult.STOPPED }) })

        val status = lifecycle.start(43126)

        assertEquals("RUNNING", status.state)
        assertEquals("http://127.0.0.1:43126", status.backendAddress)
        assertEquals("http://127.0.0.1:43127", status.workerAddress)
    }

    @Test
    fun `ワーカー停止確認不能を停止済みと扱わない`() {
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter { FakeWorker(43127, { WorkerStopResult.CONFIRMATION_UNKNOWN }) })
        lifecycle.start(43126)

        assertEquals(LocalApplicationStopResult.CONFIRMATION_UNKNOWN, lifecycle.requestShutdown())
        assertEquals("CONFIRMATION_UNKNOWN", lifecycle.status()?.state)
    }

    @Test
    fun `停止確認後は稼働中として報告しない`() {
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter { FakeWorker(43127, { WorkerStopResult.STOPPED }) })
        lifecycle.start(43126)

        assertEquals(LocalApplicationStopResult.STOPPED, lifecycle.requestShutdown())
        assertEquals("STOPPED", lifecycle.status()?.state)
    }

    @Test
    fun `通常の停止確認後にSpring終了処理が再度停止要求を出さない`() {
        var stopCalls = 0
        var releaseCalls = 0
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter {
            FakeWorker(43127, { stopCalls++; WorkerStopResult.STOPPED }, { releaseCalls++ })
        })
        lifecycle.start(43126)

        assertEquals(LocalApplicationStopResult.STOPPED, lifecycle.requestShutdown())
        lifecycle.close()

        assertEquals(1, stopCalls)
        assertEquals(1, releaseCalls)
    }

    @Test
    fun `ワーカーの起動失敗は一括起動の失敗として返り状態を公開しない`() {
        val lifecycle = DesktopAppLifecycle(OwnedWorkerStarter { throw IllegalStateException("Pythonが見つからない") })

        val failure = assertFailsWith<DesktopStartupException> { lifecycle.start(43126) }

        assertNull(lifecycle.status())
        assertEquals("ワーカーの起動または接続確認に失敗した", failure.message)
    }

    private class FakeWorker(
        override val port: Int,
        private val stopAction: () -> WorkerStopResult,
        private val releaseAction: () -> Unit = {}
    ) : OwnedWorker {
        override fun stop() = stopAction()
        override fun release() = releaseAction()
    }
}
