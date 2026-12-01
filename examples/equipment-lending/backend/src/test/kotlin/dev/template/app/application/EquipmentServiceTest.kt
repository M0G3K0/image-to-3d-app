package dev.template.app.application

import dev.template.app.domain.Equipment
import dev.template.app.domain.EquipmentRepository
import dev.template.app.support.equipment
import org.junit.jupiter.api.Test
import java.util.UUID
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull

class EquipmentServiceTest {
    private class RepositoryStub : EquipmentRepository {
        var current: Equipment? = null
        var renameResult: Equipment? = null
        var receivedName: String? = null
        var lendResult: Equipment? = null
        var returnResult: Equipment? = null
        var receivedBorrower: String? = null
        var receivedLoanId: UUID? = null
        override fun list(): List<Equipment> = error("対象外")
        override fun create(equipment: Equipment): Equipment = error("対象外")
        override fun findById(id: UUID) = current
        override fun renameIfAvailable(id: UUID, name: String): Equipment? {
            receivedName = name
            return renameResult
        }
        override fun lendIfAvailable(id: UUID, borrower: String, loanId: UUID): Equipment? {
            receivedBorrower = borrower
            receivedLoanId = loanId
            return lendResult
        }
        override fun returnIfLoanMatches(id: UUID, loanId: UUID): Equipment? {
            receivedLoanId = loanId
            return returnResult
        }
    }
    @Test fun `名前変更は正規化して保存結果を返す`() {
        val saved = equipment { name = "カメラ"; borrower = null; loanId = null }
        val repo = RepositoryStub().apply { current = saved.copy(name = "旧名"); renameResult = saved }
        assertEquals(saved, EquipmentService(repo).rename(saved.id, " カメラ "))
        assertEquals("カメラ", repo.receivedName)
    }
    @Test fun `名前変更は無効な名前と対象なしと貸出中と保存時の競合を拒否する`() {
        val repo = RepositoryStub()
        val service = EquipmentService(repo)
        val id = UUID.randomUUID()
        assertFailsWith<IllegalArgumentException> { service.rename(id, " ") }
        assertFailsWith<EquipmentNotFound> { service.rename(id, "カメラ") }
        repo.current = equipment { borrower = "田中"; loanId = UUID.randomUUID() }
        assertFailsWith<LoanConflict> { service.rename(id, "カメラ") }
        assertNull(repo.receivedName)
        repo.current = equipment { borrower = null; loanId = null }
        assertFailsWith<LoanConflict> { service.rename(id, "カメラ") }
        assertEquals("カメラ", repo.receivedName)
    }
    @Test fun `不正な借り手は対象がなくても入力不正を返す`() {
        val repo = RepositoryStub()
        assertFailsWith<IllegalArgumentException> { EquipmentService(repo).lend(UUID.randomUUID(), " ") }
        assertNull(repo.receivedLoanId)
    }
    @Test fun `貸出対象がなければ対象なしを返す`() {
        assertFailsWith<EquipmentNotFound> { EquipmentService(RepositoryStub()).lend(UUID.randomUUID(), "田中") }
    }
    @Test fun `貸出中の備品は更新せず競合を返す`() {
        val repo = RepositoryStub().apply { current = equipment { borrower = "佐藤"; loanId = UUID.randomUUID() } }
        assertFailsWith<LoanConflict> { EquipmentService(repo).lend(repo.current!!.id, "田中") }
        assertNull(repo.receivedLoanId)
    }
    @Test fun `貸出候補が保存時に競合すれば競合を返す`() {
        val repo = RepositoryStub().apply { current = equipment { borrower = null; loanId = null } }
        assertFailsWith<LoanConflict> { EquipmentService(repo).lend(repo.current!!.id, "田中") }
        assertNotNull(repo.receivedLoanId)
    }
    @Test fun `貸出は正規化した借り手と新しいIDを渡し保存結果を返す`() {
        val saved = equipment { borrower = "田中"; loanId = UUID.randomUUID(); name = "保存後の名前" }
        val repo = RepositoryStub().apply { current = equipment { id = saved.id; borrower = null; loanId = null }; lendResult = saved }
        assertEquals(saved, EquipmentService(repo).lend(saved.id, " 田中 "))
        assertEquals("田中", repo.receivedBorrower)
        assertNotNull(repo.receivedLoanId)
    }
    @Test fun `返却対象がなければ対象なしを返す`() {
        assertFailsWith<EquipmentNotFound> { EquipmentService(RepositoryStub()).returnLoan(UUID.randomUUID(), UUID.randomUUID()) }
    }
    @Test fun `貸出IDが違えば更新せず競合を返す`() {
        val repo = RepositoryStub().apply { current = equipment { borrower = "田中"; loanId = UUID.randomUUID() } }
        assertFailsWith<LoanConflict> { EquipmentService(repo).returnLoan(repo.current!!.id, UUID.randomUUID()) }
        assertNull(repo.receivedLoanId)
    }
    @Test fun `返却候補が保存時に競合すれば競合を返す`() {
        val loan = UUID.randomUUID()
        val repo = RepositoryStub().apply { current = equipment { borrower = "田中"; loanId = loan } }
        assertFailsWith<LoanConflict> { EquipmentService(repo).returnLoan(repo.current!!.id, loan) }
        assertEquals(loan, repo.receivedLoanId)
    }
    @Test fun `返却は対象の貸出IDを渡し保存結果を返す`() {
        val loan = UUID.randomUUID()
        val saved = equipment { borrower = null; loanId = null; name = "保存後の名前" }
        val repo = RepositoryStub().apply { current = equipment { id = saved.id; borrower = "田中"; loanId = loan }; returnResult = saved }
        assertEquals(saved, EquipmentService(repo).returnLoan(saved.id, loan))
        assertEquals(loan, repo.receivedLoanId)
    }
}
