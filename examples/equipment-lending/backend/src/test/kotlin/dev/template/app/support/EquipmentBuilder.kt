package dev.template.app.support

import dev.template.app.domain.Equipment
import java.util.UUID

class EquipmentBuilder {
    var id: UUID = UUID.randomUUID()
    var name: String = "テスト備品"
    var borrower: String? = null
    var loanId: UUID? = null
    fun build() = Equipment(id, name, borrower, loanId)
}

fun equipment(block: EquipmentBuilder.() -> Unit = {}) = EquipmentBuilder().apply(block).build()
