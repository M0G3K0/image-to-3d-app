package dev.template.app.infrastructure
import dev.template.app.domain.Note
import dev.template.app.domain.NoteRepository
import org.jooq.DSLContext
import org.jooq.impl.DSL
import org.springframework.stereotype.Repository
import java.util.UUID

@Repository
class JooqNoteRepository(private val db: DSLContext) : NoteRepository {
    private val notes = DSL.table(DSL.name("notes"))
    private val id = DSL.field(DSL.name("id"), UUID::class.java)
    private val content = DSL.field(DSL.name("content"), String::class.java)
    private val completed = DSL.field(DSL.name("completed"), Boolean::class.java)
    override fun save(note: Note): Note {
        db.insertInto(notes).set(id, note.id).set(content, note.content).set(completed, note.completed)
            .execute()
        return note
    }
    override fun updateContent(id: UUID, content: String): Note? =
        db.update(notes).set(this.content, content).where(this.id.eq(id)).returningResult(this.id, this.content, completed)
            .fetchOne { Note(it.get(this.id)!!, it.get(this.content)!!, it.get(completed)!!) }
    override fun updateCompleted(id: UUID, completed: Boolean): Note? =
        db.update(notes).set(this.completed, completed).where(this.id.eq(id)).returningResult(this.id, content, this.completed)
            .fetchOne { Note(it.get(this.id)!!, it.get(content)!!, it.get(this.completed)!!) }
    // 完了が先行した項目を削除しない。理由は decisions/incomplete-note-deletion.md を参照。
    override fun deleteIncomplete(id: UUID): Boolean =
        db.deleteFrom(notes).where(this.id.eq(id).and(completed.eq(false))).execute() == 1

    override fun findById(noteId: UUID): Note? = db.select(id, content, completed).from(notes).where(id.eq(noteId)).fetchOne { Note(it.get(id)!!, it.get(content)!!, it.get(completed)!!) }
    override fun findAll(): List<Note> = db.select(id, content, completed).from(notes)
        .orderBy(DSL.field(DSL.name("created_at")).desc(), id.asc()).fetch { Note(it.get(id)!!, it.get(content)!!, it.get(completed)!!) }
}
