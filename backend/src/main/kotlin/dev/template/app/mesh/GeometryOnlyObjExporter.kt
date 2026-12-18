package dev.template.app.mesh

import java.nio.charset.StandardCharsets
import kotlin.math.hypot

/** OBJの確定版から、色・テクスチャ・マテリアルを除いた形状と法線を出力する。 */
class GeometryOnlyObjExporter {
    /**
     * 頂点位置、法線、面だけを持つOBJを返す。欠けた面法線は面ごとに計算する。
     *
     * @throws ObjExportException OBJを解釈できない、または法線を計算できない場合。
     */
    fun export(source: ByteArray): ByteArray {
        val text = try {
            StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(source)).toString()
                .removePrefix("\uFEFF")
        } catch (failure: Exception) {
            throw ObjExportException("OBJはUTF-8でなければならない", failure)
        }
        val vertices = mutableListOf<Vertex>()
        val normals = mutableListOf<String>()
        val generatedNormals = mutableListOf<String>()
        val faces = mutableListOf<Face>()
        var textureCoordinateCount = 0

        text.lineSequence().forEachIndexed { lineIndex, rawLine ->
            val geometry = rawLine.substringBefore('#').trim()
            if (geometry.isEmpty()) return@forEachIndexed
            val tokens = geometry.split(Regex("\\s+"))
            when (tokens[0]) {
                "v" -> {
                    if (tokens.size !in setOf(4, 5, 7, 8)) {
                        fail(lineIndex, "頂点の座標または色の項目数が不正である")
                    }
                    val values = tokens.drop(1).map { it.toDoubleOrNull() ?: fail(lineIndex, "頂点の値が数値ではない") }
                    if (values.any { !it.isFinite() }) fail(lineIndex, "頂点の値が有限値ではない")
                    val outputTokenCount = if (tokens.size == 5 || tokens.size == 8) 5 else 4
                    vertices += Vertex(tokens.take(outputTokenCount).joinToString(" "), values.take(3))
                }
                "vt" -> {
                    if (tokens.size !in 2..4) fail(lineIndex, "テクスチャ座標を読み取れない")
                    textureCoordinateCount++
                }
                "vn" -> {
                    if (tokens.size != 4) fail(lineIndex, "法線は3座標でなければならない")
                    val coordinates = tokens.subList(1, 4).map { it.toDoubleOrNull() ?: fail(lineIndex, "法線が数値ではない") }
                    if (coordinates.any { !it.isFinite() }) fail(lineIndex, "法線が有限値ではない")
                    normals += tokens.joinToString(" ")
                }
                "f" -> {
                    if (tokens.size < 4) fail(lineIndex, "面には3つ以上の頂点が必要")
                    faces += Face(tokens.drop(1).map { parseCorner(it, vertices.size, textureCoordinateCount, normals.size, lineIndex) })
                }
                // 材質、色以外のOBJ補助情報も出力せず、形状レコードだけを残す。
                else -> Unit
            }
        }

        if (vertices.isEmpty()) throw ObjExportException("OBJに頂点がない")
        if (faces.isEmpty()) throw ObjExportException("OBJに面がない")

        faces.forEachIndexed { index, face ->
            if (face.corners.any { it.normalIndex == null }) {
                val normal = faceNormal(face, vertices)
                generatedNormals += "vn ${format(normal[0])} ${format(normal[1])} ${format(normal[2])}"
                face.generatedNormalIndex = normals.size + generatedNormals.size
            }
        }

        val output = buildList {
            vertices.forEach { add(it.outputLine) }
            normals.forEach { add(it) }
            generatedNormals.forEach { add(it) }
            faces.forEach { face ->
                add("f " + face.corners.joinToString(" ") { corner ->
                    val normalIndex = corner.normalIndex?.plus(1) ?: face.generatedNormalIndex
                        ?: throw ObjExportException("面の法線を決められない")
                    "${corner.vertexIndex + 1}//$normalIndex"
                })
            }
        }
        return (output.joinToString("\n") + "\n").toByteArray(StandardCharsets.UTF_8)
    }

    private fun parseCorner(token: String, vertexCount: Int, textureCount: Int, normalCount: Int, lineIndex: Int): Corner {
        val parts = token.split('/')
        if (parts.size !in 1..3 || parts[0].isEmpty()) fail(lineIndex, "面の頂点参照が不正")
        val vertexIndex = resolveIndex(parts[0], vertexCount, lineIndex, "頂点")
        val normalPart = when (parts.size) {
            1 -> null
            2 -> {
                if (parts[1].isEmpty()) fail(lineIndex, "面のテクスチャ参照が不正")
                resolveIndex(parts[1], textureCount, lineIndex, "テクスチャ座標")
                null
            }
            else -> {
                if (parts[1].isNotEmpty()) resolveIndex(parts[1], textureCount, lineIndex, "テクスチャ座標")
                if (parts[2].isEmpty()) null else resolveIndex(parts[2], normalCount, lineIndex, "法線")
            }
        }
        return Corner(vertexIndex, normalPart)
    }

    private fun resolveIndex(raw: String, count: Int, lineIndex: Int, label: String): Int {
        val index = raw.toIntOrNull() ?: fail(lineIndex, "${label}参照が整数ではない")
        if (index == 0) fail(lineIndex, "${label}参照に0は使えない")
        val resolved = if (index > 0) index - 1 else count + index
        if (resolved !in 0 until count) fail(lineIndex, "${label}参照が範囲外")
        return resolved
    }

    private fun faceNormal(face: Face, vertices: List<Vertex>): DoubleArray {
        val origin = vertices[face.corners.first().vertexIndex].coordinates
        var x = 0.0
        var y = 0.0
        var z = 0.0
        face.corners.indices.forEach { index ->
            val left = vertices[face.corners[index].vertexIndex].coordinates
            val right = vertices[face.corners[(index + 1) % face.corners.size].vertexIndex].coordinates
            val a = DoubleArray(3) { left[it] - origin[it] }
            val b = DoubleArray(3) { right[it] - origin[it] }
            x += a[1] * b[2] - a[2] * b[1]
            y += a[2] * b[0] - a[0] * b[2]
            z += a[0] * b[1] - a[1] * b[0]
        }
        val length = hypot(hypot(x, y), z)
        if (!length.isFinite() || length == 0.0) throw ObjExportException("面法線を計算できない")
        return doubleArrayOf(x / length, y / length, z / length)
    }

    private fun format(value: Double): String = java.lang.Double.toString(value)

    private fun fail(lineIndex: Int, reason: String): Nothing =
        throw ObjExportException("OBJ ${lineIndex + 1}行目: $reason")

    private data class Vertex(val outputLine: String, val coordinates: List<Double>)
    private data class Corner(val vertexIndex: Int, val normalIndex: Int?)
    private data class Face(val corners: List<Corner>, var generatedNormalIndex: Int? = null)
}

class ObjExportException(message: String, cause: Throwable? = null) : IllegalArgumentException(message, cause)
