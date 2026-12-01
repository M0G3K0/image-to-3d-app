package dev.template.app.presentation

import dev.template.app.application.EquipmentService
import dev.template.app.application.EquipmentNotFound
import dev.template.app.application.LoanConflict
import dev.template.app.domain.Equipment
import org.springframework.http.HttpStatus
import org.springframework.http.ResponseEntity
import org.springframework.web.bind.annotation.*
import java.util.UUID

data class CreateEquipmentRequest(val name: String)
data class RenameEquipmentRequest(val name: String)
data class LendRequest(val borrower: String)
data class EquipmentResponse(val id: UUID, val name: String, val borrower: String?, val loanId: UUID?) {
    companion object { fun from(e: Equipment) = EquipmentResponse(e.id, e.name, e.borrower, e.loanId) }
}

@RestController
@RequestMapping("/api/equipment")
class EquipmentController(private val service: EquipmentService) {
    @GetMapping fun list() = service.list().map(EquipmentResponse::from)
    @PostMapping @ResponseStatus(HttpStatus.CREATED)
    fun create(@RequestBody request: CreateEquipmentRequest) = EquipmentResponse.from(service.create(request.name))
    @PutMapping("/{id}/name")
    fun rename(@PathVariable id: UUID, @RequestBody request: RenameEquipmentRequest) = EquipmentResponse.from(service.rename(id, request.name))
    @PostMapping("/{id}/loans")
    fun lend(@PathVariable id: UUID, @RequestBody request: LendRequest) = EquipmentResponse.from(service.lend(id, request.borrower))
    @PostMapping("/{id}/loans/{loanId}/return")
    fun returnLoan(@PathVariable id: UUID, @PathVariable loanId: UUID) = EquipmentResponse.from(service.returnLoan(id, loanId))
    @ExceptionHandler(EquipmentNotFound::class) fun notFound() = ResponseEntity.status(404).body(mapOf("error" to "equipment_not_found"))
    @ExceptionHandler(LoanConflict::class) fun conflict() = ResponseEntity.status(409).body(mapOf("error" to "loan_conflict"))
    @ExceptionHandler(IllegalArgumentException::class) fun invalid() = ResponseEntity.badRequest().body(mapOf("error" to "invalid_name"))
}
