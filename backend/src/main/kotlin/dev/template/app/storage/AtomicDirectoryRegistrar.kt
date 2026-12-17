package dev.template.app.storage

import java.io.IOException
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.nio.file.StandardCopyOption.ATOMIC_MOVE

/** 完成した一組の派生入力を、同じ管理フォルダ内で一括して公開する。 */
fun interface AtomicDirectoryRegistrar {
    fun register(stagingDirectory: Path, destinationDirectory: Path)
}

class NioAtomicDirectoryRegistrar : AtomicDirectoryRegistrar {
    override fun register(stagingDirectory: Path, destinationDirectory: Path) {
        if (Files.exists(destinationDirectory, NOFOLLOW_LINKS)) {
            throw IOException("派生入力の登録先がすでに存在する: $destinationDirectory")
        }
        try {
            Files.move(stagingDirectory, destinationDirectory, ATOMIC_MOVE)
        } catch (unsupported: AtomicMoveNotSupportedException) {
            throw IOException("派生入力の原子的な登録を利用できないため保存を中止した", unsupported)
        }
    }
}
