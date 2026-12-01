import { Component, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { FormsModule } from '@angular/forms';
import { HlmButton } from '@spartan-ng/helm/button';
interface Equipment {
  id: string;
  name: string;
  borrower: string | null;
  loanId: string | null;
}
@Component({
  selector: 'app-root',
  imports: [FormsModule, HlmButton],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  readonly equipment = signal<Equipment[]>([]);
  readonly loading = signal(true);
  readonly loadFailed = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  name = '';
  borrowers: Record<string, string> = {};
  renameDrafts: Record<string, string> = {};
  constructor(private readonly http: HttpClient) {
    this.load();
  }
  load(message = ''): void {
    this.loading.set(true);
    this.http.get<Equipment[]>('/api/equipment').subscribe({
      next: (items) => {
        this.equipment.set(items);
        this.loadFailed.set(false);
        this.loading.set(false);
        this.error.set(message);
      },
      error: () => {
        this.loading.set(false);
        this.loadFailed.set(true);
        this.error.set(
          (message ? message + ' ' : '') + '一覧を取得できませんでした。再読み込みしてください。',
        );
      },
    });
  }
  private valid(value: string): boolean {
    return [...value.trim()].length > 0 && [...value.trim()].length <= 200;
  }
  register(): void {
    if (!this.valid(this.name)) {
      this.error.set('備品名は1〜200文字で入力してください。');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.http.post<Equipment>('/api/equipment', { name: this.name.trim() }).subscribe({
      next: () => {
        this.name = '';
        this.busy.set(false);
        this.load();
      },
      error: () => {
        this.busy.set(false);
        this.error.set('登録できませんでした。結果が不明な場合は一覧を再読み込みしてください。');
      },
    });
  }
  startRename(item: Equipment): void {
    this.renameDrafts[item.id] = item.name;
  }
  deleteRename(id: string): void {
    delete this.renameDrafts[id];
  }
  rename(item: Equipment): void {
    const name = this.renameDrafts[item.id] ?? '';
    if (!this.valid(name)) {
      this.error.set('備品名は1〜200文字で入力してください。');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.http.put<Equipment>(`/api/equipment/${item.id}/name`, { name: name.trim() }).subscribe({
      next: () => {
        delete this.renameDrafts[item.id];
        this.busy.set(false);
        this.load();
      },
      error: (response) => {
        this.busy.set(false);
        this.load(
          response.status === 409
            ? '貸出中の備品は名前を変更できません。最新の状態を確認してください。'
            : '名前を変更できませんでした。結果が不明な場合は最新の状態を確認してください。',
        );
      },
    });
  }
  lend(item: Equipment): void {
    const borrower = (this.borrowers[item.id] ?? '').trim();
    if (!this.valid(borrower)) {
      this.error.set('借り手の名前は1〜200文字で入力してください。');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.http.post<Equipment>(`/api/equipment/${item.id}/loans`, { borrower }).subscribe({
      next: () => {
        delete this.borrowers[item.id];
        this.busy.set(false);
        this.load();
      },
      error: (response) => {
        this.busy.set(false);
        this.load(
          response.status === 409
            ? '既に貸出中です。最新の状態を確認してください。'
            : '貸出できませんでした。最新の状態を確認してください。',
        );
      },
    });
  }
  returnLoan(item: Equipment): void {
    if (!item.loanId) return;
    this.busy.set(true);
    this.error.set('');
    this.http
      .post<Equipment>(`/api/equipment/${item.id}/loans/${item.loanId}/return`, {})
      .subscribe({
        next: () => {
          this.busy.set(false);
          this.load();
        },
        error: (response) => {
          this.busy.set(false);
          this.load(
            response.status === 409
              ? '貸出の状態が変わりました。最新の状態を確認してください。'
              : '返却できませんでした。最新の状態を確認してください。',
          );
        },
      });
  }
}
