package dev.template.app.presentation
import dev.template.app.application.NoteAlreadyCompleted
import dev.template.app.application.NoteNotFound
import dev.template.app.application.NoteService
import dev.template.app.domain.Note
import dev.template.app.domain.NoteName
import jakarta.validation.Valid
import jakarta.validation.constraints.AssertTrue
import org.springframework.http.HttpStatus
import org.springframework.web.bind.annotation.*
import java.util.UUID

data class CreateNoteRequest(val content: String) {
    @get:AssertTrue(message = "名前は前後の空白を除いて1〜200文字にしてください")
    val validContent: Boolean get() = NoteName.isValid(content)
}
data class NoteResponse(val id: UUID, val content: String, val completed: Boolean) {
    companion object { fun from(note: Note) = NoteResponse(note.id, note.content, note.completed) }
}
@RestController
@RequestMapping("/api/notes")
class NoteController(private val service: NoteService) {
    @GetMapping fun list() = service.list().map(NoteResponse::from)
    @PostMapping @ResponseStatus(HttpStatus.CREATED)
    fun create(@Valid @RequestBody request: CreateNoteRequest) = NoteResponse.from(service.create(request.content))
    @PutMapping("/{id}/content") fun rename(@PathVariable id: UUID, @Valid @RequestBody request: CreateNoteRequest) = NoteResponse.from(service.rename(id, request.content))
    @PostMapping("/{id}/complete") fun complete(@PathVariable id: UUID) = NoteResponse.from(service.complete(id))
    @PostMapping("/{id}/reopen") fun reopen(@PathVariable id: UUID) = NoteResponse.from(service.reopen(id))
    @DeleteMapping("/{id}") @ResponseStatus(HttpStatus.NO_CONTENT)
    fun delete(@PathVariable id: UUID) = service.delete(id)

    @ExceptionHandler(NoteAlreadyCompleted::class) @ResponseStatus(HttpStatus.CONFLICT)
    fun alreadyCompleted() = mapOf("error" to "note_already_completed")

    @ExceptionHandler(NoteNotFound::class) @ResponseStatus(HttpStatus.NOT_FOUND)
    fun notFound() = mapOf("error" to "note_not_found")
}
