package dev.template.app.storage

import java.io.IOException
import java.nio.ByteBuffer
import java.nio.channels.FileChannel
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.nio.file.StandardOpenOption.WRITE
import java.util.UUID

/** 同じディレクトリ内で全内容を書き終えてから、既存メタデータを置き換える。 */
fun interface AtomicFileWriter {
    fun replace(target: Path, contents: ByteArray)
}

class NioAtomicFileWriter : AtomicFileWriter {
    override fun replace(target: Path, contents: ByteArray) {
        val directory = target.toAbsolutePath().normalize().parent
            ?: throw IOException("メタデータの保存先に親ディレクトリがない: $target")
        Files.createDirectories(directory)
        val temporary = directory.resolve(".${target.fileName}.${UUID.randomUUID()}.tmp")
        try {
            FileChannel.open(temporary, WRITE, java.nio.file.StandardOpenOption.CREATE_NEW).use { channel ->
                val buffer = ByteBuffer.wrap(contents)
                while (buffer.hasRemaining()) channel.write(buffer)
                channel.force(true)
            }
            try {
                Files.move(temporary, target, ATOMIC_MOVE, REPLACE_EXISTING)
            } catch (unsupported: AtomicMoveNotSupportedException) {
                throw IOException("原子的なメタデータ置換を利用できないため保存を中止した: $target", unsupported)
            }
        } finally {
            // 自分が作った未確定メタデータだけを片付ける。確定データには触れない。
            Files.deleteIfExists(temporary)
        }
    }
}
