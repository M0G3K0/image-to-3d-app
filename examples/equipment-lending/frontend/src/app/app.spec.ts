import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { App } from './app';

const 備品 = (
  変更: Partial<{ id: string; name: string; borrower: string | null; loanId: string | null }> = {},
) => ({
  id: '1',
  name: 'テスト備品',
  borrower: null,
  loanId: null,
  ...変更,
});

describe('備品貸出', () => {
  beforeEach(() =>
    TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }),
  );
  it('備品の登録と貸出と返却を行い一覧を更新する', () => {
    const fixture = TestBed.createComponent(App);
    const http = TestBed.inject(HttpTestingController);
    http.expectOne('/api/equipment').flush([]);
    fixture.componentInstance.name = ' カメラ ';
    fixture.componentInstance.register();
    const create = http.expectOne('/api/equipment');
    expect(create.request.method).toBe('POST');
    expect(create.request.body).toEqual({ name: 'カメラ' });
    create.flush({ id: '1', name: 'カメラ', borrower: null, loanId: null });
    const equipment = 備品({ id: '1', name: 'カメラ', borrower: null, loanId: null });
    http.expectOne('/api/equipment').flush([equipment]);
    expect(fixture.componentInstance.equipment()).toEqual([equipment]);
    fixture.componentInstance.borrowers['1'] = '田中';
    fixture.componentInstance.lend(equipment);
    const loan = http.expectOne('/api/equipment/1/loans');
    expect(loan.request.method).toBe('POST');
    expect(loan.request.body).toEqual({ borrower: '田中' });
    const lent = { ...equipment, borrower: '田中', loanId: 'loan-1' };
    loan.flush(lent);
    http.expectOne('/api/equipment').flush([lent]);
    expect(fixture.componentInstance.equipment()).toEqual([lent]);
    fixture.componentInstance.returnLoan(lent);
    const returned = http.expectOne('/api/equipment/1/loans/loan-1/return');
    expect(returned.request.method).toBe('POST');
    returned.flush(equipment);
    http.expectOne('/api/equipment').flush([equipment]);
    expect(fixture.componentInstance.equipment()).toEqual([equipment]);
    http.verify();
  });
});

it('競合時に入力を残して最新の貸出状況を取得する', () => {
  TestBed.configureTestingModule({
    imports: [App],
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  const fixture = TestBed.createComponent(App);
  const http = TestBed.inject(HttpTestingController);
  const item = 備品({ id: '1', borrower: null, loanId: null });
  http.expectOne('/api/equipment').flush([item]);
  fixture.componentInstance.borrowers['1'] = '田中';
  fixture.componentInstance.lend(item);
  http.expectOne('/api/equipment/1/loans').flush({}, { status: 409, statusText: 'Conflict' });
  http.expectOne('/api/equipment').flush([{ ...item, borrower: '佐藤', loanId: '2' }]);
  fixture.detectChanges();
  expect(fixture.nativeElement.textContent).toContain('佐藤');
  expect(fixture.nativeElement.textContent).toContain('既に貸出中');
  expect(fixture.componentInstance.borrowers['1']).toBe('田中');
  http.verify();
});

it('名前を変更して一覧を更新し、貸出中には編集開始を表示しない', async () => {
  TestBed.configureTestingModule({
    imports: [App],
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  const fixture = TestBed.createComponent(App);
  const http = TestBed.inject(HttpTestingController);
  const item = 備品();
  http.expectOne('/api/equipment').flush([item]);
  fixture.detectChanges();
  const button = Array.from(
    fixture.nativeElement.querySelectorAll('button') as NodeListOf<HTMLButtonElement>,
  ).find((element) => element.textContent?.includes('名前を変更'))!;
  button.click();
  fixture.detectChanges();
  fixture.componentInstance.renameDrafts[item.id] = ' カメラ ';
  fixture.componentInstance.rename(item);
  fixture.detectChanges();
  await fixture.whenStable();
  expect((fixture.nativeElement.querySelector('#rename-1') as HTMLInputElement).disabled).toBe(
    true,
  );
  const request = http.expectOne('/api/equipment/1/name');
  expect(request.request.method).toBe('PUT');
  expect(request.request.body).toEqual({ name: 'カメラ' });
  request.flush({ ...item, name: 'カメラ' });
  http
    .expectOne('/api/equipment')
    .flush([{ ...item, name: 'カメラ', borrower: '田中', loanId: '2' }]);
  fixture.detectChanges();
  expect(fixture.nativeElement.textContent).toContain('カメラ');
  expect(fixture.nativeElement.textContent).not.toContain('名前を変更');
  http.verify();
});

it('名前の入力不正を拒否し競合時に入力を保持する', () => {
  TestBed.configureTestingModule({
    imports: [App],
    providers: [provideHttpClient(), provideHttpClientTesting()],
  });
  const fixture = TestBed.createComponent(App);
  const http = TestBed.inject(HttpTestingController);
  const item = 備品();
  http.expectOne('/api/equipment').flush([item]);
  fixture.componentInstance.startRename(item);
  for (const name of [' ', '😀'.repeat(201)]) {
    fixture.componentInstance.renameDrafts[item.id] = name;
    fixture.componentInstance.rename(item);
    http.expectNone('/api/equipment/1/name');
    expect(fixture.componentInstance.error()).toContain('1〜200文字');
  }
  fixture.componentInstance.renameDrafts[item.id] = '新しい名前';
  fixture.componentInstance.rename(item);
  http.expectOne('/api/equipment/1/name').flush({}, { status: 409, statusText: 'Conflict' });
  http.expectOne('/api/equipment').flush([{ ...item, borrower: '田中', loanId: '2' }]);
  fixture.detectChanges();
  expect(fixture.componentInstance.renameDrafts[item.id]).toBe('新しい名前');
  expect(fixture.nativeElement.textContent).toContain('貸出中の備品は名前を変更できません');
  http.verify();
});
