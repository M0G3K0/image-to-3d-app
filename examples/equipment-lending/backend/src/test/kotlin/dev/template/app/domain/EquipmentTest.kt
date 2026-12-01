package dev.template.app.domain

import dev.template.app.support.equipment
import org.junit.jupiter.api.Test
import java.util.UUID
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull

class EquipmentTest {
    @Test fun `生成時に名前の前後の空白を除く`() {
        assertEquals("カメラ", Equipment.create(" カメラ ").name)
    }
    @Test fun `空白だけの名前を拒否する`() {
        assertFailsWith<IllegalArgumentException> { Equipment.create("   ") }
    }
    @Test fun `200コードポイントを受け付け201コードポイントを拒否する`() {
        val name = "😀".repeat(200)
        assertEquals(name, Equipment.create(name).name)
        assertFailsWith<IllegalArgumentException> { Equipment.create(name + "😀") }
    }
    @Test fun `利用可能な備品の名前を正規化して変更する`() {
        val item = equipment { borrower = null; loanId = null }
        val renamed = item.rename(" カメラ ")
        assertEquals(item.id, renamed.id)
        assertEquals("カメラ", renamed.name)
        assertNull(renamed.loanId)
        assertEquals("😀".repeat(200), item.rename("😀".repeat(200)).name)
        assertFailsWith<IllegalArgumentException> { item.rename(" ") }
        assertFailsWith<IllegalArgumentException> { item.rename("😀".repeat(201)) }
    }
    @Test fun `貸出中の備品の名前変更を拒否する`() {
        val item = equipment { borrower = "田中"; loanId = UUID.randomUUID() }
        assertFailsWith<InvalidLoanState> { item.rename("カメラ") }
    }
    @Test fun `借り手と貸出IDの片方だけの状態は生成できない`() {
        assertFailsWith<IllegalArgumentException> { equipment { borrower = "田中"; loanId = null } }
        assertFailsWith<IllegalArgumentException> { equipment { borrower = null; loanId = UUID.randomUUID() } }
    }
    @Test fun `不正な名前と借り手はcopyでも拒否する`() {
        val item = equipment()
        assertFailsWith<IllegalArgumentException> { item.copy(name = " ") }
        assertFailsWith<IllegalArgumentException> { item.copy(borrower = " ", loanId = UUID.randomUUID()) }
        assertFailsWith<IllegalArgumentException> { item.copy(borrower = "😀".repeat(201), loanId = UUID.randomUUID()) }
    }
    @Test fun `貸出は借り手を正規化し新しい貸出IDを持つ候補を返す`() {
        val item = equipment { borrower = null; loanId = null }
        val lent = item.lend(" 田中 ")
        assertEquals(item.id, lent.id)
        assertEquals(item.name, lent.name)
        assertEquals("田中", lent.borrower)
        assertNotNull(lent.loanId)
        assertNull(item.loanId)
    }
    @Test fun `貸出中は再貸出を拒否する`() {
        val item = equipment { borrower = "田中"; loanId = UUID.randomUUID() }
        assertFailsWith<InvalidLoanState> { item.lend("佐藤") }
    }
    @Test fun `借り手の200コードポイントを受け付け201コードポイントを拒否する`() {
        val item = equipment { borrower = null; loanId = null }
        assertEquals("😀".repeat(200), item.lend("😀".repeat(200)).borrower)
        assertFailsWith<IllegalArgumentException> { item.lend("😀".repeat(201)) }
        assertFailsWith<IllegalArgumentException> { item.lend(" ") }
    }
    @Test fun `現在の貸出IDで返却すると利用可能な候補になる`() {
        val id = UUID.randomUUID()
        val item = equipment { borrower = "田中"; loanId = id }
        val returned = item.returnLoan(id)
        assertEquals(item.id, returned.id)
        assertEquals(item.name, returned.name)
        assertNull(returned.borrower)
        assertNull(returned.loanId)
        assertEquals(id, item.loanId)
    }
    @Test fun `異なる貸出IDと貸出のない備品の返却を拒否する`() {
        val item = equipment { borrower = "田中"; loanId = UUID.randomUUID() }
        assertFailsWith<InvalidLoanState> { item.returnLoan(UUID.randomUUID()) }
        assertFailsWith<InvalidLoanState> { equipment { borrower = null; loanId = null }.returnLoan(UUID.randomUUID()) }
    }
}
