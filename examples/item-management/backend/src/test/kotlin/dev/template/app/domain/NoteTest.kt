package dev.template.app.domain
import dev.template.app.support.note
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import kotlin.test.assertEquals
import kotlin.test.assertTrue
class NoteTest {
    @Test fun `登録時に名前の前後の空白を取り除く`() { assertEquals("hello", Note.create(" hello ").content) }
    @Test fun `空白だけの名前を拒否する`() { assertThrows<IllegalArgumentException> { Note.create("   ") } }
    @Test fun `完了操作を繰り返しても完了のまま`() { val n = note().complete(); assertTrue(n.completed); assertEquals(n, n.complete()) }
    @Test fun `名前は200文字を許可し201文字を拒否する`() {
        assertEquals(200, Note.create("あ".repeat(200)).content.length)
        assertThrows<IllegalArgumentException> { Note.create("あ".repeat(201)) }
    }
    @Test fun `名前の変更では識別子と完了状態を保つ`() {
        val original = note { completed = true }
        val changed = original.rename(" 新しい名前 ")
        assertEquals(original.id, changed.id)
        assertTrue(changed.completed)
        assertEquals("新しい名前", changed.content)
    }

    @Test fun `ドメインは空白を除いた後に名前の長さを確認する`() {
        assertEquals(200, Note.create(" " + "あ".repeat(200) + " ").content.length)
    }
    @Test fun `絵文字や結合文字を見た目の文字として数える`() {
        val emoji = "👨‍👩‍👧‍👦"
        assertEquals(emoji.repeat(200), Note.create("  " + emoji.repeat(200) + "  ").content)
        assertThrows<IllegalArgumentException> { Note.create(emoji.repeat(201)) }
        assertEquals("e\u0301".repeat(200), Note.create("e\u0301".repeat(200)).content)
    }

}
