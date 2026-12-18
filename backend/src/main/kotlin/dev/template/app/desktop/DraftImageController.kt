package dev.template.app.desktop

import dev.template.app.job.DraftId
import dev.template.app.job.DraftImageImport
import dev.template.app.job.DraftRepository
import jakarta.servlet.http.HttpServletRequest
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.MediaType
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RequestParam
import org.springframework.web.bind.annotation.RestController
import org.springframework.web.multipart.MultipartFile
import java.util.UUID

data class DraftImageCreatedResponse(
    val draftId: String,
    val width: Int,
    val height: Int,
    val inputImageUrl: String
)

data class CurrentDraftResponse(val draftId: String)

/** 画像の取り込みと、向き補正済みPNGの同一オリジン取得を提供する。 */
@RestController
@Profile("desktop")
@RequestMapping("/api/drafts")
class DraftImageController(
    private val drafts: DraftRepository,
    private val lifecycle: DesktopAppLifecycle
) {
    @GetMapping("/current")
    fun currentDraft(): ResponseEntity<Any> {
        val draftId = drafts.currentDraftId()
            ?: return ResponseEntity.status(HttpStatus.NO_CONTENT)
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .build()
        return ResponseEntity.ok()
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .body(CurrentDraftResponse(draftId.value.toString()))
    }

    @PostMapping(consumes = [MediaType.MULTIPART_FORM_DATA_VALUE])
    fun create(
        @RequestParam("originalFile") originalFile: MultipartFile,
        @RequestParam("orientedImagePng") orientedImagePng: MultipartFile,
        @RequestParam width: Int,
        @RequestParam height: Int,
        servletRequest: HttpServletRequest
    ): ResponseEntity<Any> {
        if (!sameOrigin(servletRequest)) return error(HttpStatus.FORBIDDEN, "same_origin_required")
        return try {
            if (originalFile.size > DraftImageImportPolicy.MAX_ORIGINAL_BYTES ||
                orientedImagePng.size > DraftImageImportPolicy.MAX_ORIENTED_PNG_BYTES
            ) {
                return error(HttpStatus.BAD_REQUEST, "invalid_or_unsupported_image")
            }
            val originalBytes = originalFile.bytes
            val orientedBytes = orientedImagePng.bytes
            DraftImageImportPolicy.validate(originalBytes, orientedBytes, width, height)
            val record = drafts.createFromImage(
                DraftImageImport(originalBytes, orientedBytes, width, height)
            )
            ResponseEntity.status(HttpStatus.CREATED).body(
                DraftImageCreatedResponse(
                    draftId = record.id.value.toString(),
                    width = record.width,
                    height = record.height,
                    inputImageUrl = "/api/drafts/${record.id.value}/input-image"
                )
            )
        } catch (failure: IllegalArgumentException) {
            error(HttpStatus.BAD_REQUEST, "invalid_or_unsupported_image")
        }
    }

    @GetMapping("/{draftId}/input-image")
    fun inputImage(@PathVariable draftId: UUID): ResponseEntity<Any> {
        val image = try {
            drafts.readInputImage(DraftId(draftId))
        } catch (failure: NoSuchElementException) {
            null
        } ?: return error(HttpStatus.NOT_FOUND, "draft_not_found")

        return ResponseEntity.ok()
            .contentType(MediaType.IMAGE_PNG)
            .header(HttpHeaders.CACHE_CONTROL, "no-store")
            .header("X-Image-Width", image.width.toString())
            .header("X-Image-Height", image.height.toString())
            .body(image.png)
    }

    private fun sameOrigin(request: HttpServletRequest): Boolean =
        lifecycle.status()?.backendAddress?.let { request.getHeader(HttpHeaders.ORIGIN) == it } == true

    private fun error(status: HttpStatus, reason: String): ResponseEntity<Any> =
        ResponseEntity.status(status).body(MaskApiError(reason))
}

/**
 * ブラウザー側のデコード前処理に対応するサーバー側の入力境界。
 * クライアントの MIME 宣言ではなくファイル署名と寸法を検証する。
 */
object DraftImageImportPolicy {
    const val MAX_ORIGINAL_BYTES: Int = 20 * 1024 * 1024
    const val MAX_ORIENTED_PNG_BYTES: Int = 80 * 1024 * 1024
    const val MAX_PIXELS: Long = 16_000_000

    fun validate(originalFile: ByteArray, orientedPng: ByteArray, width: Int, height: Int) {
        require(originalFile.isNotEmpty()) { "元画像を空にできない" }
        require(originalFile.size <= MAX_ORIGINAL_BYTES) { "元画像が上限を超えている" }
        require(orientedPng.isNotEmpty() && orientedPng.size <= MAX_ORIENTED_PNG_BYTES) { "向き補正後画像が空または上限を超えている" }
        require(width > 0 && height > 0) { "画像寸法は1以上でなければならない" }
        require(width.toLong() * height.toLong() <= MAX_PIXELS) { "展開後の画素数が上限を超えている" }
        require(supportedFormat(originalFile)) { "PNG・JPEG・WebP以外の形式は受け付けない" }
        require(isPng(orientedPng)) { "向き補正後画像はPNGでなければならない" }
        require(pngDimensions(orientedPng) == (width to height)) { "向き補正後PNGの寸法と登録寸法が一致しない" }
    }

    private fun supportedFormat(bytes: ByteArray): Boolean {
        val png = byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)
        if (bytes.size >= png.size && bytes.copyOfRange(0, png.size).contentEquals(png)) return true
        if (bytes.size >= 3 && bytes[0] == 0xff.toByte() && bytes[1] == 0xd8.toByte() && bytes[2] == 0xff.toByte()) return true
        return bytes.size >= 12 &&
            bytes.copyOfRange(0, 4).contentEquals("RIFF".toByteArray(Charsets.US_ASCII)) &&
            bytes.copyOfRange(8, 12).contentEquals("WEBP".toByteArray(Charsets.US_ASCII))
    }

    private fun isPng(bytes: ByteArray): Boolean {
        val png = byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)
        return bytes.size >= png.size && bytes.copyOfRange(0, png.size).contentEquals(png)
    }

    private fun pngDimensions(bytes: ByteArray): Pair<Int, Int>? {
        if (bytes.size < 24 || !isPng(bytes)) return null
        val headerType = bytes.copyOfRange(12, 16).toString(Charsets.US_ASCII)
        val headerLength = unsignedInt(bytes, 8)
        if (headerType != "IHDR" || headerLength != 13L) return null
        val width = unsignedInt(bytes, 16)
        val height = unsignedInt(bytes, 20)
        if (width !in 1..Int.MAX_VALUE.toLong() || height !in 1..Int.MAX_VALUE.toLong()) return null
        return width.toInt() to height.toInt()
    }

    private fun unsignedInt(bytes: ByteArray, offset: Int): Long =
        ((bytes[offset].toLong() and 0xff) shl 24) or
            ((bytes[offset + 1].toLong() and 0xff) shl 16) or
            ((bytes[offset + 2].toLong() and 0xff) shl 8) or
            (bytes[offset + 3].toLong() and 0xff)
}
