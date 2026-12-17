package dev.template.app.storage

import dev.template.app.job.JobId
import dev.template.app.job.JobWriteCoordinator
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardOpenOption.CREATE
import java.nio.file.StandardOpenOption.WRITE
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.locks.ReentrantLock

/** 同一プロセス内と同一データ領域を使う別プロセス間で、ジョブ単位の変更を直列化する。 */
class JobFileWriteCoordinator(root: Path) : JobWriteCoordinator {
    private val normalizedRoot = root.toAbsolutePath().normalize()

    override fun <T> withJobWriteLock(jobId: JobId, action: () -> T): T {
        val key = "${normalizedRoot}::${jobId.value}"
        val localLock = localLocks.computeIfAbsent(key) { ReentrantLock() }
        localLock.lock()
        try {
            val nestedKeys = heldLocks.get()
            if (key in nestedKeys) return action()

            val lockDirectory = normalizedRoot.resolve(".locks")
            Files.createDirectories(lockDirectory)
            val lockFile = lockDirectory.resolve("${jobId.value}.lock")
            FileChannel.open(lockFile, CREATE, WRITE).use { channel ->
                channel.lock().use {
                    nestedKeys.add(key)
                    try {
                        return action()
                    } finally {
                        nestedKeys.remove(key)
                        if (nestedKeys.isEmpty()) heldLocks.remove()
                    }
                }
            }
        } finally {
            localLock.unlock()
        }
    }

    private companion object {
        val localLocks = ConcurrentHashMap<String, ReentrantLock>()
        val heldLocks = ThreadLocal.withInitial { mutableSetOf<String>() }
    }
}
