package dev.template.app.application
import dev.template.app.domain.Note
import dev.template.app.domain.NoteRepository
import org.springframework.stereotype.Service
import org.springframework.transaction.annotation.Transactional
import java.util.UUID

class NoteNotFound(val id: UUID) : RuntimeException()
class NoteAlreadyCompleted(val id: UUID) : RuntimeException()
@Service
class NoteService(private val repository: NoteRepository) {
    fun create(content: String) = repository.save(Note.create(content))
    fun list() = repository.findAll()

    @Transactional
    fun delete(id: UUID) {
        if (repository.deleteIncomplete(id)) return
        if (repository.findById(id) == null) throw NoteNotFound(id)
        throw NoteAlreadyCompleted(id)
    }

    @Transactional fun rename(id: UUID, content: String): Note = repository.updateContent(id, (repository.findById(id) ?: throw NoteNotFound(id)).rename(content).content) ?: throw NoteNotFound(id)
    @Transactional fun complete(id: UUID): Note = repository.updateCompleted(id, (repository.findById(id) ?: throw NoteNotFound(id)).complete().completed) ?: throw NoteNotFound(id)
    @Transactional
    fun reopen(id: UUID): Note {
        val note = repository.findById(id) ?: throw NoteNotFound(id)
        return repository.updateCompleted(id, note.reopen().completed) ?: throw NoteNotFound(id)
    }
}
