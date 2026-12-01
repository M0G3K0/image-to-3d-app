package dev.template.app.infrastructure

import dev.template.app.domain.Equipment
import dev.template.app.domain.EquipmentRepository
import org.jooq.DSLContext
import org.jooq.Record
import org.jooq.impl.DSL
import org.springframework.stereotype.Repository
import java.util.UUID

@Repository
class JooqEquipmentRepository(private val db: DSLContext) : EquipmentRepository {
    private val table = DSL.table(DSL.name("equipment"))
    private val id = DSL.field(DSL.name("id"), UUID::class.java)
    private val name = DSL.field(DSL.name("name"), String::class.java)
    private val borrower = DSL.field(DSL.name("borrower"), String::class.java)
    private val loanId = DSL.field(DSL.name("loan_id"), UUID::class.java)
    private fun equipment(record: Record) = Equipment(record[id]!!, record[name]!!, record[borrower], record[loanId])
    override fun list() = db.select(id, name, borrower, loanId).from(table).orderBy(name, id).fetch().map(::equipment)
    override fun create(equipment: Equipment): Equipment {
        db.insertInto(table).set(id, equipment.id).set(name, equipment.name).execute()
        return equipment
    }
    override fun findById(id: UUID): Equipment? = db.select(this.id, name, borrower, loanId)
        .from(table).where(this.id.eq(id)).fetchOne()?.let(::equipment)
    override fun renameIfAvailable(id: UUID, name: String): Equipment? = db.update(table)
        .set(this.name, name)
        .where(this.id.eq(id).and(this.loanId.isNull)).returning(this.id, this.name, borrower, loanId)
        .fetchOne()?.let(::equipment)
    override fun lendIfAvailable(id: UUID, borrower: String, loanId: UUID): Equipment? = db.update(table)
        .set(this.borrower, borrower).set(this.loanId, loanId)
        .where(this.id.eq(id).and(this.loanId.isNull)).returning(this.id, name, this.borrower, this.loanId)
        .fetchOne()?.let(::equipment)
    override fun returnIfLoanMatches(id: UUID, loanId: UUID): Equipment? = db.update(table)
        .setNull(borrower).setNull(this.loanId)
        .where(this.id.eq(id).and(this.loanId.eq(loanId))).returning(this.id, name, borrower, this.loanId)
        .fetchOne()?.let(::equipment)
}
