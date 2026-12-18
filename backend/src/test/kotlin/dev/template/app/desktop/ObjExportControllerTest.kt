package dev.template.app.desktop

import dev.template.app.job.ExportSelectedVersionAsObj
import dev.template.app.job.FinalizedResultFile
import dev.template.app.job.FinalizedResultReader
import dev.template.app.job.JobId
import dev.template.app.job.ResultId
import dev.template.app.mesh.GeometryOnlyObjExporter
import java.util.UUID
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.springframework.http.HttpHeaders
import org.springframework.http.HttpStatus

class ObjExportControllerTest {
    @Test
    fun `明示した版IDの形状を添付ファイルとして返す`() {
        val jobId = uuid(1)
        val versionId = uuid(2)
        val reader = FinalizedResultReader { requestedJob, requestedVersion ->
            assertEquals(JobId(jobId), requestedJob)
            assertEquals(ResultId(versionId), requestedVersion)
            FinalizedResultFile(
                "obj",
                "v 0 0 0 1 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n".toByteArray()
            )
        }
        val controller = ObjExportController(ExportSelectedVersionAsObj(reader, GeometryOnlyObjExporter()))

        val response = controller.export(jobId, versionId)

        assertEquals(HttpStatus.OK, response.statusCode)
        assertEquals("application/octet-stream", response.headers.contentType.toString())
        assertTrue(response.headers.getFirst(HttpHeaders.CONTENT_DISPOSITION).orEmpty().contains("mesh-$versionId.obj"))
        val body = assertNotNull(response.body).decodeToString()
        assertEquals(1, body.lineSequence().count { it.startsWith("vn ") })
        assertEquals(false, body.contains("mtllib"))
    }

    @Test
    fun `登録されていない版は404を返す`() {
        val controller = ObjExportController(
            ExportSelectedVersionAsObj(FinalizedResultReader { _, _ -> null }, GeometryOnlyObjExporter())
        )

        val response = controller.export(uuid(3), uuid(4))

        assertEquals(HttpStatus.NOT_FOUND, response.statusCode)
        assertNull(response.body)
    }

    private fun uuid(number: Int) = UUID.fromString("00000000-0000-0000-0000-${number.toString().padStart(12, '0')}")
}
