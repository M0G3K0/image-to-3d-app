package dev.template.app.mesh

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class GeometryOnlyObjExporterTest {
    private val exporter = GeometryOnlyObjExporter()

    @Test
    fun `頂点色・テクスチャ・材質を除き既存法線と形状を保つ`() {
        val source = """
            mtllib sample.mtl
            o sample
            v 0 0 0 1 0 0
            v 1 0 0 0 1 0
            v 0 1 0 0 0 1
            vt 0 0
            vt 1 0
            vt 0 1
            vn 0 0 1
            usemtl colored
            f 1/1/1 2/2/1 3/3/1
        """.trimIndent().toByteArray()

        val output = exporter.export(source).decodeToString()

        assertEquals(
            """v 0 0 0
                |v 1 0 0
                |v 0 1 0
                |vn 0 0 1
                |f 1//1 2//1 3//1
                |""".trimMargin(),
            output
        )
        assertFalse(output.contains("mtllib"))
        assertFalse(output.contains("usemtl"))
        assertFalse(output.contains("vt "))
        assertTrue(output.lineSequence().filter { it.startsWith("v ") }.all { it.split(' ').size == 4 })
    }

    @Test
    fun `法線がない面には幾何から計算した法線を加える`() {
        val source = """
            v 0 0 0
            v 1 0 0
            v 0 1 0
            f 1 2 3
        """.trimIndent().toByteArray()

        val output = exporter.export(source).decodeToString()

        assertTrue(output.contains("vn 0.0 0.0 1.0\n"))
        assertTrue(output.contains("f 1//1 2//1 3//1\n"))
    }

    @Test
    fun `頂点色は除き同次座標は保持する`() {
        val source = """
            v 0 0 0 2
            v 1 0 0 1 0 0
            v 0 1 0
            f 1 2 3
        """.trimIndent().toByteArray()

        val output = exporter.export(source).decodeToString()

        assertTrue(output.contains("v 0 0 0 2\n"))
        assertTrue(output.contains("v 1 0 0\n"))
        assertFalse(output.contains("v 1 0 0 1 0 0"))
    }

    @Test
    fun `負の頂点とテクスチャ参照を正の形状参照へ正規化する`() {
        val source = """
            v 0 0 0
            v 1 0 0
            v 0 1 0
            vt 0 0
            f -3/-1 -2/-1 -1/-1
        """.trimIndent().toByteArray()

        val output = exporter.export(source).decodeToString()

        assertTrue(output.contains("f 1//1 2//1 3//1\n"))
        assertFalse(output.contains("vt "))
    }

    @Test
    fun `法線を作れない形状と不正な面参照は拒否する`() {
        val degenerate = """
            v 0 0 0
            v 1 0 0
            v 2 0 0
            f 1 2 3
        """.trimIndent().toByteArray()
        val invalidReference = """
            v 0 0 0
            v 1 0 0
            v 0 1 0
            f 1 2 4
        """.trimIndent().toByteArray()

        assertFailsWith<ObjExportException> { exporter.export(degenerate) }
        assertFailsWith<ObjExportException> { exporter.export(invalidReference) }
    }
}
