package dev.template.app.storage

import dev.template.app.job.DraftId
import dev.template.app.job.DraftWriteCoordinator
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardOpenOption.CREATE
import java.nio.file.StandardOpenOption.WRITE
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.locks.ReentrantLock

/** 同一プロセス内と同一データ領域を使う別プロセス間で、下書き単位の変更を直列化する。 */
class DraftFileWriteCoordinator(root: Path) : DraftWriteCoordinator {
    private val normalizedRoot = root.toAbsolutePath().normalize()

    override fun <T> withDraftWriteLock(draftId: DraftId, action: () -> T): T {
        val key = "${normalizedRoot}::draft::${draftId.value}"
        val localLock = localLocks.computeIfAbsent(key) { ReentrantLock() }
        localLock.lock()
        try {
            val nestedKeys = heldLocks.get()
            if (key in nestedKeys) return action()

            val lockDirectory = normalizedRoot.resolve(".locks")
            Files.createDirectories(lockDirectory)
            val lockFile = lockDirectory.resolve("draft-${draftId.value}.lock")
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
