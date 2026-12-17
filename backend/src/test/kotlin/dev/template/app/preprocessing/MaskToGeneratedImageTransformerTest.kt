package dev.template.app.preprocessing

import dev.template.app.job.ConfirmedMaskReference
import dev.template.app.job.ImageReference
import java.awt.Color
import java.io.ByteArrayInputStream
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull

class MaskToGeneratedImageTransformerTest {
    private val transformer = MaskToGeneratedImageTransformer()

    @Test
    fun `マスク外接矩形を最大座標まで含めて正方形PNGへ配置し透明度を合成する`() {
        val image = orientedImage(width = 5, height = 6)
        setPixel(image, x = 1, y = 1, red = 10, green = 20, blue = 30, alpha = 255)
        setPixel(image, x = 2, y = 2, red = 200, green = 100, blue = 0, alpha = 128)
        setPixel(image, x = 1, y = 2, red = 0, green = 255, blue = 123, alpha = 0)
        setPixel(image, x = 3, y = 4, red = 200, green = 201, blue = 202, alpha = 255)
        val coverage = ConfirmedMaskCoverage(
            reference = ConfirmedMaskReference("masks/confirmed-v2"),
            width = 5,
            height = 6,
            values = DoubleArray(30) { index ->
                val x = index % 5
                val y = index / 5
                when {
                    x == 2 && y == 2 -> 0.5
                    x in 1..3 && y in 1..4 -> 1.0
                    else -> 0.0
                }
            }
        )
        val imageBefore = image.rgb.copyOf()
        val alphaBefore = image.alpha?.copyOf()
        val coverageBefore = coverage.values.copyOf()

        val transformed = transformer.transform(image, coverage)

        val decoded = decodePng(transformed.png)
        assertEquals(4, decoded.width)
        assertEquals(4, decoded.height)
        assertRgb(decoded, x = 0, y = 0, red = 10, green = 20, blue = 30)
        assertRgb(decoded, x = 2, y = 3, red = 200, green = 201, blue = 202)
        assertRgb(decoded, x = 3, y = 3, red = 127, green = 127, blue = 127)
        assertRgb(decoded, x = 1, y = 1, red = 145, green = 120, blue = 95)
        assertRgb(decoded, x = 0, y = 1, red = 127, green = 127, blue = 127)
        assertEquals(1, transformed.conditions.cropRectangle.left)
        assertEquals(1, transformed.conditions.cropRectangle.top)
        assertEquals(3, transformed.conditions.cropRectangle.right)
        assertEquals(4, transformed.conditions.cropRectangle.bottom)
        assertEquals("mask-image-v1", transformed.conditions.transformContractVersion)
        assertEquals(image.reference, transformed.conditions.sourceImage)
        assertEquals(coverage.reference, transformed.conditions.confirmedMask)
        assertContentEquals(imageBefore, image.rgb)
        assertContentEquals(alphaBefore, image.alpha)
        assertContentEquals(coverageBefore, coverage.values)
    }

    @Test
    fun `アルファを持たない入力は不透明として合成する`() {
        val image = OrientedRgbImage(
            reference = ImageReference("images/opaque"),
            width = 1,
            height = 1,
            rgb = byteArrayOf(40, 80, 120)
        )
        val mask = ConfirmedMaskCoverage(
            reference = ConfirmedMaskReference("masks/one-pixel"),
            width = 1,
            height = 1,
            values = doubleArrayOf(1.0)
        )

        val transformed = transformer.transform(image, mask)

        assertRgb(decodePng(transformed.png), x = 0, y = 0, red = 40, green = 80, blue = 120)
    }

    @Test
    fun `空マスクを拒否する`() {
        val image = orientedImage(width = 2, height = 2)
        val mask = ConfirmedMaskCoverage(
            reference = ConfirmedMaskReference("masks/empty"),
            width = 2,
            height = 2,
            values = DoubleArray(4)
        )

        assertFailsWith<EmptyConfirmedMaskException> { transformer.transform(image, mask) }
    }

    @Test
    fun `画像とマスクの寸法が異なる場合は拒否する`() {
        val image = orientedImage(width = 2, height = 2)
        val mask = ConfirmedMaskCoverage(
            reference = ConfirmedMaskReference("masks/wrong-size"),
            width = 1,
            height = 4,
            values = DoubleArray(4) { 1.0 }
        )

        assertFailsWith<IllegalArgumentException> { transformer.transform(image, mask) }
    }

    @Test
    fun `有限範囲外の被覆値を拒否する`() {
        assertFailsWith<IllegalArgumentException> {
            ConfirmedMaskCoverage(
                reference = ConfirmedMaskReference("masks/invalid"),
                width = 2,
                height = 2,
                values = doubleArrayOf(1.0, Double.NaN, 0.0, 0.0)
            )
        }
    }

    private fun orientedImage(width: Int, height: Int): OrientedRgbImage = OrientedRgbImage(
        reference = ImageReference("images/oriented-source"),
        width = width,
        height = height,
        rgb = ByteArray(width * height * 3),
        alpha = ByteArray(width * height) { 0xff.toByte() }
    )

    private fun setPixel(
        image: OrientedRgbImage,
        x: Int,
        y: Int,
        red: Int,
        green: Int,
        blue: Int,
        alpha: Int
    ) {
        val index = (y * image.width + x) * 3
        image.rgb[index] = red.toByte()
        image.rgb[index + 1] = green.toByte()
        image.rgb[index + 2] = blue.toByte()
        image.alpha?.set(y * image.width + x, alpha.toByte())
    }

    private fun decodePng(png: ByteArray) = assertNotNull(ImageIO.read(ByteArrayInputStream(png)))

    private fun assertRgb(image: java.awt.image.BufferedImage, x: Int, y: Int, red: Int, green: Int, blue: Int) {
        val actual = Color(image.getRGB(x, y))
        assertEquals(red, actual.red)
        assertEquals(green, actual.green)
        assertEquals(blue, actual.blue)
    }
}
