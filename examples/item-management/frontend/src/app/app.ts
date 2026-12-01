import { Component, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { HlmButton } from '@spartan-ng/helm/button';
import { FormsModule } from '@angular/forms';
interface Note {
  id: string;
  content: string;
  completed: boolean;
}
@Component({
  selector: 'app-root',
  imports: [FormsModule, HlmButton],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  private http = inject(HttpClient);
  notes = signal<Note[]>([]);
  content = '';
  error = signal('');
  saving = signal(false);
  editingId = signal<string | null>(null);
  editContent = '';
  editSaving = signal(false);
  deletingId = signal<string | null>(null);
  constructor() {
    this.load();
  }
  load(message = '') {
    this.http.get<Note[]>('/api/notes').subscribe({
      next: (notes) => {
        this.notes.set(notes);
        this.error.set(message);
      },
      error: () =>
        this.error.set(
          message ? message + ' 一覧の更新に失敗しました。' : '読み込みに失敗しました。',
        ),
    });
  }
  private isValidName(content: string): boolean {
    const normalized = content.trim();
    if (!normalized) return false;
    const segmenter = new Intl.Segmenter('und', { granularity: 'grapheme' });
    let count = 0;
    for (const _ of segmenter.segment(normalized)) if (++count > 200) return false;
    return true;
  }
  canSaveName(content: string): boolean {
    return this.isValidName(content);
  }
  add() {
    const content = this.content.trim();
    if (!this.isValidName(content) || this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    this.http.post<Note>('/api/notes', { content }).subscribe({
      next: () => {
        this.content = '';
        this.saving.set(false);
        this.load();
      },
      error: () => {
        this.error.set('保存に失敗しました。');
        this.saving.set(false);
      },
    });
  }
  startEdit(note: Note) {
    this.editContent = note.content;
    this.editingId.set(note.id);
    this.error.set('');
  }
  cancelEdit() {
    if (!this.editSaving()) this.editingId.set(null);
  }
  rename(note: Note) {
    const content = this.editContent.trim();
    if (!this.isValidName(content) || this.editSaving()) return;
    this.editSaving.set(true);
    this.error.set('');
    this.http.put<Note>(`/api/notes/${note.id}/content`, { content }).subscribe({
      next: () => {
        this.editSaving.set(false);
        this.editingId.set(null);
        this.load();
      },
      error: () => {
        this.editSaving.set(false);
        this.error.set('名前の変更に失敗しました。');
      },
    });
  }
  complete(note: Note) {
    this.changeCompletion(note, 'complete');
  }
  reopen(note: Note) {
    this.changeCompletion(note, 'reopen');
  }

  private changeCompletion(note: Note, action: 'complete' | 'reopen') {
    this.http.post<Note>(`/api/notes/${note.id}/${action}`, {}).subscribe({
      next: () => this.load(),
      error: () => this.error.set('状態の変更に失敗しました。'),
    });
  }
  delete(note: Note) {
    if (
      note.completed ||
      this.deletingId() ||
      !window.confirm(`「${note.content}」を削除しますか？削除すると復元できません。`)
    )
      return;
    this.deletingId.set(note.id);
    this.error.set('');
    this.http.delete<void>(`/api/notes/${note.id}`).subscribe({
      next: () => {
        if (this.editingId() === note.id) this.editingId.set(null);
        this.notes.update((notes) => notes.filter((item) => item.id !== note.id));
        this.deletingId.set(null);
        this.load();
      },
      error: (response) => {
        this.deletingId.set(null);
        if (response.status === 409) {
          const message = '完了済みの項目は削除できません。';
          this.error.set(message);
          this.load(message);
        } else this.error.set('削除に失敗しました。');
      },
    });
  }
}
