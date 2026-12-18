import { By } from '@angular/platform-browser';
import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { App } from './app';
import { MaskEditor } from './mask-editor/mask-editor';
import {
  ThreeViewportRendererFactory,
  ViewportRenderer,
} from './mesh-viewport/three-viewport-renderer';

describe('App', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    const renderer: ViewportRenderer = {
      setPixelRatio: vi.fn(),
      setSize: vi.fn(),
      setAnimationLoop: vi.fn(),
      render: vi.fn(),
      dispose: vi.fn(),
    };
    TestBed.configureTestingModule({
      imports: [App],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ThreeViewportRendererFactory, useValue: { create: vi.fn(() => renderer) } },
      ],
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
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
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
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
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

  it('lays out a job list, a larger central viewport, and selected-job details', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    await fixture.whenStable();
    fixture.detectChanges();

    const root: HTMLElement = fixture.nativeElement;
    expect(root.querySelector('#jobs-heading')?.textContent).toContain('ジョブ一覧');
    expect(root.querySelector('#mesh-heading')?.textContent).toContain('3D表示');
    expect(root.querySelector('#details-heading')?.textContent).toContain('ジョブ詳細');
    expect(root.querySelector('.viewport-panel')).not.toBeNull();
    expect(root.querySelector('.preview-canvas')?.getAttribute('aria-label')).toBe('3D表示領域');
    expect(root.textContent).toContain('表示対象のメッシュ版が選択されていません。');
    expect(root.querySelector('[aria-label="メッシュ表示方式"]')).not.toBeNull();
    expect(root.textContent).toContain('参照グリッド');
    expect(root.querySelector('.workspace-grid')?.children.length).toBe(3);
  });

  it('switches the central workspace between 3D display and mask-edit views', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    await fixture.whenStable();
    fixture.detectChanges();

    const root: HTMLElement = fixture.nativeElement;
    const maskButton = Array.from(root.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('マスク編集'),
    );
    maskButton?.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(root.querySelector('#mask-heading')?.textContent).toContain('マスク編集');
    expect(root.querySelector('.mask-canvas')).not.toBeNull();
    expect(root.querySelector<HTMLElement>('.mask-canvas')?.hidden).toBe(false);
    expect(root.querySelector<HTMLElement>('.preview-canvas')?.hidden).toBe(true);
    expect(root.textContent).toContain('マスクを指定・修正');
    expect(root.querySelector('input[type="file"]')?.getAttribute('accept')).toBe(
      'image/png,image/jpeg,image/webp',
    );
    expect(root.querySelector('.workspace-panel.is-active')?.classList).toContain('viewport-panel');
    expect(root.textContent).toContain('操作対象: マスク編集');

    const meshButton = Array.from(root.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('3D表示'),
    );
    meshButton?.click();
    fixture.detectChanges();

    expect(root.querySelector('#mesh-heading')?.textContent).toContain('3D表示');
    expect(root.querySelector<HTMLElement>('.mask-canvas')?.hidden).toBe(true);
    expect(root.querySelector<HTMLElement>('.preview-canvas')?.hidden).toBe(false);
    expect(root.textContent).toContain('操作対象: 3D表示');
  });

  it('ビュー切替時もマスク編集状態を保持する', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    await fixture.whenStable();
    fixture.detectChanges();

    const root: HTMLElement = fixture.nativeElement;
    const mask = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    mask.dirty = true;
    mask.message = '保存待ちの編集';

    root.querySelector<HTMLButtonElement>('.view-button:first-child')?.click();
    fixture.detectChanges();
    root.querySelector<HTMLButtonElement>('.view-button:nth-child(2)')?.click();
    fixture.detectChanges();

    expect(fixture.debugElement.query(By.directive(MaskEditor)).componentInstance).toBe(mask);
    expect(mask.dirty).toBe(true);
    expect(mask.message).toBe('保存待ちの編集');
  });

  it('visually marks the region that receives interaction as active', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    await fixture.whenStable();
    fixture.detectChanges();

    const root: HTMLElement = fixture.nativeElement;
    const detailsPanel = root.querySelector<HTMLElement>('.details-panel');
    detailsPanel?.click();
    fixture.detectChanges();

    expect(detailsPanel?.classList).toContain('is-active');
    expect(root.querySelector('.jobs-panel')?.classList).not.toContain('is-active');
    expect(root.textContent).toContain('操作対象: ジョブ詳細');
  });
});
