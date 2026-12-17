import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { App } from './app';

describe('App', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('shows the actual local endpoints returned by the running application', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    expect(fixture.componentInstance.status()?.backendAddress).toBe('http://127.0.0.1:49152');
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('http://127.0.0.1:49152');
    expect(fixture.nativeElement.textContent).toContain('http://127.0.0.1:49153');
    expect(fixture.nativeElement.textContent).toContain('アプリを終了');
  });

  it('shows a confirmed shutdown or an explicit unknown result', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    await fixture.whenStable();
    fixture.detectChanges();

    fixture.nativeElement.querySelector('button').click();
    http
      .expectOne('/api/app/shutdown')
      .flush({ state: 'CONFIRMATION_UNKNOWN' }, { status: 202, statusText: 'Accepted' });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('停止確認不能');
  });
});
