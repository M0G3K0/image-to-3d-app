package dev.template.app.worker

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.time.Duration
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class WorkerProcessStopperTest {
    @Test
    fun `協調停止要求の後にProcessハンドルで停止を確認する`() {
        val process = FakeProcess()
        val events = mutableListOf<String>()

        val result = WorkerProcessStopper(
            process = process,
            requestCooperativeStop = {
                events += "request"
                process.stopFromRequest()
            },
            gracefulWait = Duration.ofMillis(1),
            terminationWait = Duration.ofMillis(1),
            forceWait = Duration.ofMillis(1)
        ).stop()

        assertEquals(WorkerStopResult.STOPPED, result)
        assertEquals(listOf("request"), events)
        assertTrue(process.events.isEmpty())
        assertEquals(0, process.forcibleDestroyCalls)
    }

    @Test
    fun `停止要求が応答しない場合は所有Processだけに通常終了を要求する`() {
        val process = FakeProcess(stopOnDestroy = true)

        val result = WorkerProcessStopper(
            process = process,
            requestCooperativeStop = { throw IllegalStateException("response unavailable") },
            gracefulWait = Duration.ofMillis(1),
            terminationWait = Duration.ofMillis(1),
            forceWait = Duration.ofMillis(1)
        ).stop()

        assertEquals(WorkerStopResult.STOPPED, result)
        assertEquals(1, process.destroyCalls)
        assertEquals(0, process.forcibleDestroyCalls)
    }

    @Test
    fun `通常終了で停止しなければ同じProcessハンドルを強制終了して確認する`() {
        val process = FakeProcess(stopOnDestroy = false, stopOnForce = true)

        val result = WorkerProcessStopper(
            process = process,
            requestCooperativeStop = {},
            gracefulWait = Duration.ofMillis(1),
            terminationWait = Duration.ofMillis(1),
            forceWait = Duration.ofMillis(1)
        ).stop()

        assertEquals(WorkerStopResult.STOPPED, result)
        assertEquals(1, process.destroyCalls)
        assertEquals(1, process.forcibleDestroyCalls)
        assertFalse(process.isAlive)
    }

    @Test
    fun `強制終了後も停止を確認できなければ不明を返す`() {
        val process = FakeProcess(stopOnDestroy = false, stopOnForce = false)

        val result = WorkerProcessStopper(
            process = process,
            requestCooperativeStop = {},
            gracefulWait = Duration.ofMillis(1),
            terminationWait = Duration.ofMillis(1),
            forceWait = Duration.ofMillis(1)
        ).stop()

        assertEquals(WorkerStopResult.CONFIRMATION_UNKNOWN, result)
        assertTrue(process.isAlive)
        assertEquals(1, process.forcibleDestroyCalls)
    }

    @Test
    fun `既に停止済みのProcessには終了要求を送らない`() {
        val process = FakeProcess(initiallyAlive = false)

        val result = WorkerProcessStopper(
            process = process,
            requestCooperativeStop = { error("停止要求を送ってはいけない") },
            gracefulWait = Duration.ofMillis(1),
            terminationWait = Duration.ofMillis(1),
            forceWait = Duration.ofMillis(1)
        ).stop()

        assertEquals(WorkerStopResult.STOPPED, result)
        assertEquals(0, process.destroyCalls)
        assertEquals(0, process.forcibleDestroyCalls)
    }

    private class FakeProcess(
        initiallyAlive: Boolean = true,
        private val stopOnDestroy: Boolean = false,
        private val stopOnForce: Boolean = false
    ) : Process() {
        var alive: Boolean = initiallyAlive
            private set
        var destroyCalls: Int = 0
            private set
        var forcibleDestroyCalls: Int = 0
            private set
        val events = mutableListOf<String>()

        override fun getOutputStream(): OutputStream = ByteArrayOutputStream()
        override fun getInputStream(): InputStream = ByteArrayInputStream(ByteArray(0))
        override fun getErrorStream(): InputStream = ByteArrayInputStream(ByteArray(0))

        override fun waitFor(): Int {
            if (alive) throw IllegalThreadStateException("process is alive")
            return 0
        }

        override fun waitFor(timeout: Long, unit: TimeUnit): Boolean = !alive

        override fun exitValue(): Int {
            if (alive) throw IllegalThreadStateException("process is alive")
            return 0
        }

        override fun destroy() {
            destroyCalls++
            events += "destroy"
            if (stopOnDestroy) alive = false
        }

        override fun destroyForcibly(): Process {
            forcibleDestroyCalls++
            events += "destroyForcibly"
            if (stopOnForce) alive = false
            return this
        }

        override fun isAlive(): Boolean = alive

        fun stopFromRequest() {
            alive = false
        }
    }
}
