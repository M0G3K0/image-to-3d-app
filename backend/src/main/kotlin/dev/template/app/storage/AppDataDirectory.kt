package dev.template.app.storage

import java.nio.file.Path

/** OSごとのアプリ用データ領域。画面から保存先を変更する機能は持たない。 */
object AppDataDirectory {
    fun resolve(
        osName: String = System.getProperty("os.name"),
        userHome: Path = Path.of(System.getProperty("user.home")),
        environment: Map<String, String> = System.getenv()
    ): Path = when {
        osName.startsWith("Windows", ignoreCase = true) ->
            Path.of(environment["LOCALAPPDATA"] ?: userHome.resolve("AppData/Local").toString())
                .resolve("ImageTo3DApp")
        osName.startsWith("Mac", ignoreCase = true) || osName.startsWith("Darwin", ignoreCase = true) ->
            userHome.resolve("Library/Application Support/ImageTo3DApp")
        else -> {
            val xdgDataHome = environment["XDG_DATA_HOME"]?.let { Path.of(it) }?.takeIf { it.isAbsolute }
            (xdgDataHome ?: userHome.resolve(".local/share")).resolve("image-to-3d-app")
        }
    }.toAbsolutePath().normalize()
}
