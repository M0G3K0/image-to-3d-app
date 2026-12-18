package dev.template.app.desktop

import dev.template.app.job.FinalizedResultFile
import dev.template.app.job.FinalizedResultReader
import dev.template.app.job.GetMeshVersion
import dev.template.app.job.JobId
import dev.template.app.job.MeshVersionReadResult
import dev.template.app.job.ResultId
import java.io.IOException
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNull
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus
import org.springframework.http.MediaType

class MeshVersionControllerTest {
    @Test
    fun `要求された版のOBJを変更せず no-store で返す`() {
        val jobId = uuid(1)
        val versionId = uuid(2)
        val obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n".toByteArray()
        val controller = MeshVersionController(
            GetMeshVersion(FinalizedResultReader { requestedJob, requestedVersion ->
                assertEquals(JobId(jobId), requestedJob)
                assertEquals(ResultId(versionId), requestedVersion)
                FinalizedResultFile("obj", obj)
            })
        )

        val response = controller.read(jobId, versionId)

        assertEquals(HttpStatus.OK, response.statusCode)
        assertEquals(MediaType.parseMediaType("text/plain;charset=UTF-8"), response.headers.contentType)
        assertEquals("no-store", response.headers.getFirst(HttpHeaders.CACHE_CONTROL))
        assertNull(response.headers.getFirst(HttpHeaders.CONTENT_DISPOSITION))
        assertContentEquals(obj, response.body)
    }

    @Test
    fun `版がない場合は no-store の404を返す`() {
        val controller = MeshVersionController(GetMeshVersion(FinalizedResultReader { _, _ -> null }))

        val response = controller.read(uuid(3), uuid(4))

        assertEquals(HttpStatus.NOT_FOUND, response.statusCode)
        assertEquals("no-store", response.headers.getFirst(HttpHeaders.CACHE_CONTROL))
        assertNull(response.body)
    }

    @Test
    fun `OBJ以外の版は no-store のエラーを返す`() {
        val controller = MeshVersionController(
            GetMeshVersion(FinalizedResultReader { _, _ -> FinalizedResultFile("glb", byteArrayOf(1)) })
        )

        val response = controller.read(uuid(5), uuid(6))

        assertEquals(HttpStatus.UNSUPPORTED_MEDIA_TYPE, response.statusCode)
        assertEquals("no-store", response.headers.getFirst(HttpHeaders.CACHE_CONTROL))
        assertNull(response.body)
    }

    @Test
    fun `読み取り不能は no-store のサーバーエラーとして返す`() {
        val controller = MeshVersionController(
            GetMeshVersion(FinalizedResultReader { _, _ -> throw IOException("保存ファイルを読めない") })
        )

        val response = controller.read(uuid(7), uuid(8))

        assertEquals(HttpStatus.INTERNAL_SERVER_ERROR, response.statusCode)
        assertEquals("no-store", response.headers.getFirst(HttpHeaders.CACHE_CONTROL))
        assertNull(response.body)
    }

    @Test
    fun `古い形式識別子なしのOBJ結果も明示版IDで取得できる`() {
        val obj = "v 0 0 0\n".toByteArray()
        val controller = MeshVersionController(
            GetMeshVersion(FinalizedResultReader { _, _ -> FinalizedResultFile(null, obj) })
        )

        val response = controller.read(uuid(9), uuid(10))

        assertEquals(HttpStatus.OK, response.statusCode)
        assertContentEquals(obj, response.body)
    }

    private fun uuid(number: Int) =
        UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}

