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
import { MeshViewport } from './mesh-viewport/mesh-viewport';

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
    const maskButton = Array.from(root.querySelectorAll<HTMLButtonElement>('button')).find(
      (button) => button.textContent?.includes('マスク編集'),
    );
    const maskEditor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    maskEditor.maskStateReady = true;
    (maskEditor as unknown as { undoHistory: Uint8Array[] }).undoHistory = [new Uint8Array()];
    const undo = vi.spyOn(maskEditor, 'undo').mockImplementation(() => {});
    maskButton?.focus();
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
    expect(fixture.componentInstance.activeArea()).toBe('application');
    expect(root.textContent).toContain('操作対象: アプリ全体');

    const undoWhileToolbarFocused = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(undoWhileToolbarFocused);
    expect(undoWhileToolbarFocused.defaultPrevented).toBe(false);
    expect(undo).not.toHaveBeenCalled();

    const meshButton = Array.from(root.querySelectorAll<HTMLButtonElement>('button')).find(
      (button) => button.textContent?.includes('3D表示'),
    );
    const viewport = fixture.debugElement.query(By.directive(MeshViewport))
      .componentInstance as MeshViewport;
    viewport.loadState.set('ready');
    const setFixedView = vi.spyOn(viewport, 'setFixedView');
    meshButton?.focus();
    meshButton?.click();
    fixture.detectChanges();

    expect(root.querySelector('#mesh-heading')?.textContent).toContain('3D表示');
    expect(root.querySelector<HTMLElement>('.mask-canvas')?.hidden).toBe(true);
    expect(root.querySelector<HTMLElement>('.preview-canvas')?.hidden).toBe(false);
    expect(fixture.componentInstance.activeArea()).toBe('application');
    expect(root.textContent).toContain('操作対象: アプリ全体');

    const viewWhileToolbarFocused = new KeyboardEvent('keydown', {
      key: '1',
      code: 'Digit1',
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(viewWhileToolbarFocused);
    expect(viewWhileToolbarFocused.defaultPrevented).toBe(false);
    expect(setFixedView).not.toHaveBeenCalled();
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

  it('一元管理した割当を一覧に表示し、アプリ全体キーと3D表示キーを分ける', async () => {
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
    const toggle = root.querySelector('.shortcut-toggle') as HTMLButtonElement;
    expect(toggle.textContent).toContain('設定・情報');
    const openList = new KeyboardEvent('keydown', {
      key: '?',
      shiftKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(openList);
    fixture.detectChanges();
    expect(root.querySelector('#keyboard-shortcut-list')?.textContent).toContain('Ctrl+Z / ⌘Z');
    expect(root.querySelector('#keyboard-shortcut-list')?.textContent).toContain('3D表示中');
    expect(root.querySelector('#keyboard-shortcut-list')?.textContent).toContain('Ctrl+数字は');
    expect(root.querySelector('#keyboard-shortcut-list')?.textContent).toContain('後続 #360');
    expect(fixture.componentInstance.activeArea()).toBe('workspace');

    const closeList = new KeyboardEvent('keydown', {
      key: '?',
      shiftKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(closeList);
    fixture.detectChanges();
    expect(root.querySelector('#keyboard-shortcut-list')).toBeNull();
    expect(closeList.defaultPrevented).toBe(true);
    expect(fixture.componentInstance.activeArea()).toBe('workspace');

    const viewport = fixture.debugElement.query(By.directive(MeshViewport))
      .componentInstance as MeshViewport;
    viewport.loadState.set('ready');
    const setFixedView = vi.spyOn(viewport, 'setFixedView');
    const viewAfterClose = new KeyboardEvent('keydown', {
      key: '1',
      code: 'Digit1',
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(viewAfterClose);
    expect(setFixedView).toHaveBeenCalledWith('front');
    expect(viewAfterClose.defaultPrevented).toBe(true);

    const viewButton = root.querySelector('.view-button') as HTMLButtonElement;
    viewButton.focus();
    fixture.detectChanges();
    const toolbarKey = new KeyboardEvent('keydown', {
      key: '1',
      code: 'Digit1',
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(toolbarKey);
    expect(toolbarKey.defaultPrevented).toBe(false);

    fixture.componentInstance.showMeshView();
    root.querySelector<HTMLElement>('.viewport-panel')?.focus();
    fixture.detectChanges();
    viewport.loadState.set('ready');
    const meshUndo = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(meshUndo);
    expect(meshUndo.defaultPrevented).toBe(true);
    expect(fixture.componentInstance.message()).toContain('API接続は後続 #360');

    const frontView = setFixedView;
    const fixedViews = ['front', 'back', 'left', 'right', 'top', 'bottom'] as const;
    fixedViews.forEach((view, index) => {
      const number = String(index + 1);
      const shortcut = new KeyboardEvent('keydown', {
        key: number,
        code: `Digit${number}`,
        bubbles: true,
        cancelable: true,
      });
      window.dispatchEvent(shortcut);
      expect(frontView).toHaveBeenLastCalledWith(view);
      expect(shortcut.defaultPrevented).toBe(true);
    });

    const fitView = vi.spyOn(viewport, 'fitView');
    const homeView = vi.spyOn(viewport, 'setHomeView');
    const projection = vi.spyOn(viewport, 'toggleProjection');
    for (const [key, action] of [
      ['f', fitView],
      ['h', homeView],
      ['p', projection],
    ] as const) {
      const shortcut = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true });
      window.dispatchEvent(shortcut);
      expect(action).toHaveBeenCalledOnce();
      expect(shortcut.defaultPrevented).toBe(true);
      action.mockClear();
    }

    const input = document.createElement('input');
    root.append(input);
    input.focus();
    const nativeUndo = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(nativeUndo);
    expect(nativeUndo.defaultPrevented).toBe(false);
  });
});
