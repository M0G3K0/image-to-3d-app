import { vi } from 'vitest';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { App } from './app';
const 項目 = (変更: Partial<{ id: string; content: string; completed: boolean }> = {}) => ({
  id: '1',
  content: 'テスト項目',
  completed: false,
  ...変更,
});

describe('項目管理', () => {
  beforeEach(() =>
    TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }),
  );
  it('APIから項目を取得して表示する', async () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/notes').flush([項目({ content: 'hello' })]);
    fixture.detectChanges();
    await fixture.whenStable();
    expect(fixture.nativeElement.textContent).toContain('hello');
    http.verify();
  });
  it('名前を登録して一覧を更新する', () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/notes').flush([]);
    fixture.componentInstance.content = ' new ';
    fixture.componentInstance.add();
    const req = http.expectOne('/api/notes');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ content: 'new' });
    req.flush(項目({ content: 'new' }));
    http.expectOne('/api/notes').flush([項目({ content: 'new' })]);
    expect(fixture.componentInstance.notes()[0].content).toBe('new');
    http.verify();
  });
  it('完了の要求を送る', () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    const note = 項目({ content: 'hello' });
    http.expectOne('/api/notes').flush([note]);
    fixture.componentInstance.complete(note);
    const request = http.expectOne('/api/notes/1/complete');
    expect(request.request.method).toBe('POST');
    request.flush({ ...note, completed: true });
    http.expectOne('/api/notes').flush([{ ...note, completed: true }]);
    http.verify();
  });
  it('完了項目を未完了に戻す', () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    const note = 項目({ content: 'hello', completed: true });
    http.expectOne('/api/notes').flush([note]);
    fixture.detectChanges();
    const buttons = () =>
      Array.from(
        fixture.nativeElement.querySelectorAll('li button') as NodeListOf<HTMLButtonElement>,
      );
    buttons()
      .find((button) => button.textContent.trim() === '未完了に戻す')!
      .click();
    const request = http.expectOne('/api/notes/1/reopen');
    expect(request.request.method).toBe('POST');
    request.flush({ ...note, completed: false });
    http.expectOne('/api/notes').flush([{ ...note, completed: false }]);
    fixture.detectChanges();
    expect(buttons().map((button) => button.textContent.trim())).toContain('完了にする');
    http.verify();
  });
  it('空白だけの名前を送信しない', () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/notes').flush([]);
    fixture.componentInstance.content = '  ';
    fixture.componentInstance.add();
    http.verify();
  });
  it('完了項目の名前を変更して保存結果を表示する', async () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/notes').flush([項目({ content: 'old', completed: true })]);
    fixture.detectChanges();
    await fixture.whenStable();
    const button: HTMLButtonElement = fixture.nativeElement.querySelector(
      '[aria-label="oldの名前を変更"]',
    );
    button.click();
    fixture.detectChanges();
    await fixture.whenStable();
    const input: HTMLInputElement = fixture.nativeElement.querySelector('#edit-1');
    input.value = ' new ';
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    fixture.nativeElement.querySelector('form.edit').dispatchEvent(new Event('submit'));
    const request = http.expectOne('/api/notes/1/content');
    expect(request.request.method).toBe('PUT');
    expect(request.request.body).toEqual({ content: 'new' });
    request.flush(項目({ content: 'new', completed: true }));
    http.expectOne('/api/notes').flush([項目({ content: 'new', completed: true })]);
    fixture.detectChanges();
    await fixture.whenStable();
    expect(fixture.nativeElement.textContent).toContain('new');
    expect(fixture.nativeElement.textContent).toContain('完了');
    http.verify();
  });

  it('確認した未完了項目を削除して一覧を更新する', async () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    const incomplete = 項目({ content: 'mistake', completed: false });
    const completed = 項目({ id: '2', content: 'finished', completed: true });
    http.expectOne('/api/notes').flush([incomplete, completed]);
    fixture.detectChanges();
    await fixture.whenStable();
    expect(fixture.nativeElement.querySelector('[aria-label="finishedを削除"]')).toBeNull();
    const button: HTMLButtonElement = fixture.nativeElement.querySelector(
      '[aria-label="mistakeを削除"]',
    );
    expect(button).toBeTruthy();
    const confirm = vi
      .spyOn(window, 'confirm')
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    try {
      button.click();
      http.expectNone('/api/notes/1');
      button.click();
      const request = http.expectOne('/api/notes/1');
      expect(request.request.method).toBe('DELETE');
      request.flush(null, { status: 204, statusText: 'No Content' });
      http.expectOne('/api/notes').flush([completed]);
      fixture.detectChanges();
      expect(fixture.nativeElement.textContent).not.toContain('mistake');
      expect(fixture.nativeElement.textContent).toContain('finished');
      http.verify();
    } finally {
      confirm.mockRestore();
    }
  });

  it('削除の競合時に理由と完了状態を表示する', async () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    const note = 項目({ content: 'conflict', completed: false });
    http.expectOne('/api/notes').flush([note]);
    fixture.detectChanges();
    await fixture.whenStable();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    try {
      fixture.nativeElement.querySelector('[aria-label="conflictを削除"]').click();
      http
        .expectOne('/api/notes/1')
        .flush({ error: 'note_already_completed' }, { status: 409, statusText: 'Conflict' });
      http.expectOne('/api/notes').flush([{ ...note, completed: true }]);
      fixture.detectChanges();
      await fixture.whenStable();
      expect(fixture.nativeElement.textContent).toContain('完了済みの項目は削除できません。');
      expect(fixture.nativeElement.querySelector('[aria-label="conflictを削除"]')).toBeNull();
      expect(fixture.nativeElement.textContent).toContain('未完了に戻す');
      http.verify();
    } finally {
      confirm.mockRestore();
    }
  });
  it('絵文字200文字の名前に変更でき201文字の登録を送信しない', () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    const 元 = 項目({ completed: true });
    const 絵文字 = '👨‍👩‍👧‍👦';
    http.expectOne('/api/notes').flush([元]);
    fixture.componentInstance.editContent = '  ' + 絵文字.repeat(200) + '  ';
    fixture.componentInstance.rename(元);
    const req = http.expectOne('/api/notes/1/content');
    expect(req.request.body).toEqual({ content: 絵文字.repeat(200) });
    req.flush({ ...元, content: 絵文字.repeat(200) });
    http.expectOne('/api/notes').flush([{ ...元, content: 絵文字.repeat(200) }]);
    fixture.componentInstance.content = 絵文字.repeat(201);
    fixture.componentInstance.add();
    http.expectNone('/api/notes');
    http.verify();
  });
});
