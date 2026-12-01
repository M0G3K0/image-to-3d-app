package dev.template.app.support

import dev.template.app.domain.Note
import java.util.UUID

class NoteBuilder {
    var id: UUID = UUID.randomUUID()
    var content: String = "テスト項目"
    var completed: Boolean = false
    fun build(): Note = Note(id, content, completed)
}

fun note(block: NoteBuilder.() -> Unit = {}): Note = NoteBuilder().apply(block).build()
