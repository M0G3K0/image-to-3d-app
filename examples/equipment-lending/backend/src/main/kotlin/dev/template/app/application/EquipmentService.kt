package dev.template.app.application

import dev.template.app.domain.Equipment
import dev.template.app.domain.EquipmentRepository
import dev.template.app.domain.InvalidLoanState
import dev.template.app.domain.validName
import org.springframework.stereotype.Service
import java.util.UUID

class EquipmentNotFound : RuntimeException()
class LoanConflict : RuntimeException()

@Service
class EquipmentService(private val repository: EquipmentRepository) {
    /** 保存されている備品の一覧を返す。 */
    fun list() = repository.list()
    /**
     * 名前の前後の空白を除き、利用可能な備品を登録して返す。
     * @param name 備品名。空白を除いた後に1〜200コードポイントであること。
     * @throws IllegalArgumentException 名前が条件を満たさない場合。
     */
    fun create(name: String) = repository.create(Equipment.create(name))
    /** 利用可能な備品の名前を変更する。無効な名前、対象なし、貸出中は失敗する。 */
    fun rename(id: UUID, name: String): Equipment {
        val normalized = validName(name)
        val current = repository.findById(id) ?: throw EquipmentNotFound()
        val candidate = try { current.rename(normalized) } catch (_: InvalidLoanState) { throw LoanConflict() }
        return repository.renameIfAvailable(id, candidate.name) ?: throw LoanConflict()
    }
    /**
     * 利用可能な備品を貸し出し、保存後の備品を返す。
     * @param id 備品のID。
     * @param borrower 借り手。空白を除いた後に1〜200コードポイントであること。
     * @throws IllegalArgumentException 借り手の名前が条件を満たさない場合。
     * @throws EquipmentNotFound 備品が見つからない場合。
     * @throws LoanConflict 貸出状態が条件に合わない場合。
     */
    fun lend(id: UUID, borrower: String): Equipment {
        val normalized = validName(borrower)
        val current = repository.findById(id) ?: throw EquipmentNotFound()
        val candidate = try { current.lend(normalized) } catch (_: InvalidLoanState) { throw LoanConflict() }
        return repository.lendIfAvailable(id, candidate.borrower!!, candidate.loanId!!) ?: throw LoanConflict()
    }
    /**
     * 指定した貸出を返却し、保存後の備品を返す。
     * @param id 備品のID。
     * @param loanId 現在の貸出ID。
     * @throws EquipmentNotFound 備品が見つからない場合。
     * @throws LoanConflict 貸出状態が条件に合わない場合。
     */
    fun returnLoan(id: UUID, loanId: UUID): Equipment {
        val current = repository.findById(id) ?: throw EquipmentNotFound()
        try { current.returnLoan(loanId) } catch (_: InvalidLoanState) { throw LoanConflict() }
        return repository.returnIfLoanMatches(id, loanId) ?: throw LoanConflict()
    }
}
