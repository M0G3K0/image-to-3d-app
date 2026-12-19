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

  afterEach(() => {
    for (const request of http.match('/api/jobs')) {
      request.flush({ jobs: [] });
    }
    http.verify();
  });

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
    const list = http.expectOne('/api/jobs');
    expect(list.request.method).toBe('GET');
    expect(list.request.headers.get('Cache-Control')).toBe('no-store');
    list.flush({ jobs: [] });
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

  it('マスク確定直後の選択中ジョブ詳細から結果版なしで再編集を始める', async () => {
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

    const jobId = 'job-confirmed-input';
    const maskEditor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    maskEditor.jobConfirmed.emit(jobId);
    http.expectOne(`/api/jobs/${jobId}/input`).flush({
      annotation: null,
      inputImageUrl: `/api/jobs/${jobId}/input-image`,
    });
    http.expectOne(`/api/jobs/${jobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    const component = fixture.componentInstance;
    expect(component.selectedJobId()).toBe(jobId);
    expect(component.currentVersionId()).toBeNull();
    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    const startDraftFromJob = vi.spyOn(editor, 'startDraftFromJob').mockImplementation(() => {});
    const button = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('button'),
    ).find((candidate) => candidate.textContent?.includes('確定済みマスクを再編集'));

    expect(button?.disabled).toBe(false);
    button?.click();
    fixture.detectChanges();

    expect(startDraftFromJob).toHaveBeenCalledWith(jobId);
    expect(component.workspaceView()).toBe('mask');
    expect(component.activeArea()).toBe('workspace');
  });

  it('生成開始を一度だけ送り、開始した実行IDを再照会して成功結果を表示する', async () => {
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

    const jobId = 'job-generation-start';
    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    editor.jobConfirmed.emit(jobId);
    http.expectOne(`/api/jobs/${jobId}/input`).flush({
      annotation: null,
      inputImageUrl: `/api/jobs/${jobId}/input-image`,
    });
    http.expectOne(`/api/jobs/${jobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    const root = fixture.nativeElement as HTMLElement;
    const button = Array.from(root.querySelectorAll<HTMLButtonElement>('button')).find(
      (candidate) => candidate.textContent?.includes('生成を開始'),
    );
    expect(button?.disabled).toBe(false);
    button?.click();
    fixture.detectChanges();

    const post = http.expectOne(`/api/jobs/${jobId}/generation`);
    expect(post.request.method).toBe('POST');
    expect(post.request.headers.get('Cache-Control')).toBe('no-store');
    const executionId = post.request.body.executionId as string;
    expect(executionId.length).toBeGreaterThan(0);
    post.flush(
      { executionId, state: 'RUNNING', resultId: null, failureReason: null },
      { status: 202, statusText: 'Accepted' },
    );
    fixture.detectChanges();
    expect(button?.disabled).toBe(true);

    const query = http.expectOne(`/api/jobs/${jobId}/executions/${executionId}`);
    expect(query.request.method).toBe('GET');
    expect(query.request.headers.get('Cache-Control')).toBe('no-store');
    query.flush({
      executionId,
      state: 'SUCCEEDED',
      resultId: 'result-generation',
      failureReason: null,
    });
    await fixture.whenStable();
    fixture.detectChanges();
    http
      .expectOne(`/api/jobs/${jobId}/versions/result-generation/mesh`)
      .flush('o triangle\\nv 0 0 0\\nv 1 0 0\\nv 0 1 0\\nf 1 2 3\\n');
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.componentInstance.generationState()).toBe('SUCCEEDED');
    expect(fixture.componentInstance.currentVersionId()).toBe('result-generation');
    expect(root.textContent).toContain('生成が完了し、結果を保存しました。');
    fixture.destroy();
  });

  it('重い処理中の拒否理由を画面に表示して再送しない', async () => {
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

    const jobId = 'job-generation-busy';
    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    editor.jobConfirmed.emit(jobId);
    http.expectOne(`/api/jobs/${jobId}/input`).flush({
      annotation: null,
      inputImageUrl: `/api/jobs/${jobId}/input-image`,
    });
    http.expectOne(`/api/jobs/${jobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    const button = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('button'),
    ).find((candidate) => candidate.textContent?.includes('生成を開始'));
    button?.click();
    const post = http.expectOne(`/api/jobs/${jobId}/generation`);
    post.flush({ reason: 'worker_busy' }, { status: 409, statusText: 'Conflict' });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.componentInstance.generationState()).toBe('FAILED');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('別の重い処理が実行中');
    http.expectNone(`/api/jobs/${jobId}/generation`);
    fixture.destroy();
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
    expect(root.querySelector('#keyboard-shortcut-list')?.textContent).toContain(
      '選択中ジョブの版履歴',
    );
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
    expect(fixture.componentInstance.message()).toContain('操作するジョブが選択されていません');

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

  it('確定したジョブの現在版を読み、undo後の版をメッシュ取得へ渡す', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    await fixture.whenStable();

    const jobId = 'job-selected';
    const childVersion = 'version-child';
    const parentVersion = 'version-parent';
    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    editor.jobConfirmed.emit(jobId);
    http.expectOne(`/api/jobs/${jobId}/input`).flush({
      annotation: '裏側を確認してください。',
      inputImageUrl: `/api/jobs/${jobId}/input-image`,
    });
    http.expectOne(`/api/jobs/${jobId}/current-version`).flush({ currentVersionId: childVersion });
    await fixture.whenStable();
    fixture.detectChanges();

    const app = fixture.componentInstance;
    const viewport = fixture.debugElement.query(By.directive(MeshViewport))
      .componentInstance as MeshViewport;
    expect(app.selectedJobId()).toBe(jobId);
    expect(app.selectedJobAnnotation()).toBe('裏側を確認してください。');
    expect(app.selectedJobInputImageUrl()).toBe(`/api/jobs/${jobId}/input-image`);
    expect(app.currentVersionId()).toBe(childVersion);
    expect(viewport.jobId).toBe(jobId);
    expect(viewport.versionId).toBe(childVersion);
    http
      .expectOne(`/api/jobs/${jobId}/versions/${childVersion}/mesh`)
      .flush('o triangle\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('裏側を確認してください。');
    expect(
      fixture.nativeElement.querySelector('img[alt="ジョブの入力画像"]')?.getAttribute('src'),
    ).toBe(`/api/jobs/${jobId}/input-image`);

    app.setActiveArea('workspace');
    const undo = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(undo);
    expect(undo.defaultPrevented).toBe(true);
    http.expectOne(`/api/jobs/${jobId}/undo`).flush({ currentVersionId: parentVersion });
    await fixture.whenStable();
    fixture.detectChanges();
    expect(app.currentVersionId()).toBe(parentVersion);
    expect(viewport.versionId).toBe(parentVersion);
    http
      .expectOne(`/api/jobs/${jobId}/versions/${parentVersion}/mesh`)
      .flush('o triangle\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');
    await fixture.whenStable();

    const noUndo = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(noUndo);
    http
      .expectOne(`/api/jobs/${jobId}/undo`)
      .flush({ reason: 'no_undo_candidate' }, { status: 409, statusText: 'Conflict' });
    await fixture.whenStable();
    expect(app.currentVersionId()).toBe(parentVersion);
    expect(app.message()).toContain('これ以上戻せるメッシュ版はありません');
    http.expectNone(`/api/jobs/${jobId}/current-version`);

    const input = document.createElement('input');
    fixture.nativeElement.append(input);
    input.focus();
    const nativeUndo = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(nativeUndo);
    expect(nativeUndo.defaultPrevented).toBe(false);
    http.expectNone((request) => request.url.endsWith('/undo'));

    app.setActiveArea('workspace');
    input.blur();
    const viewShortcut = new KeyboardEvent('keydown', {
      key: '1',
      code: 'Digit1',
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(viewShortcut);
    expect(viewShortcut.defaultPrevented).toBe(true);
    http.expectNone((request) => request.url.endsWith('/undo') || request.url.endsWith('/redo'));
    fixture.destroy();
  });

  it('履歴移動前に始まった現在版の応答でundo後の表示を上書きしない', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    await fixture.whenStable();

    const jobId = 'job-race';
    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    editor.jobConfirmed.emit(jobId);
    http.expectOne(`/api/jobs/${jobId}/input`).flush({ annotation: null, inputImageUrl: null });
    const currentRead = http.expectOne(`/api/jobs/${jobId}/current-version`);

    const undo = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(undo);
    http.expectOne(`/api/jobs/${jobId}/undo`).flush({ currentVersionId: 'version-parent' });
    await fixture.whenStable();
    fixture.detectChanges();

    currentRead.flush({ currentVersionId: 'version-child-before-undo' });
    await fixture.whenStable();
    fixture.detectChanges();
    expect(fixture.componentInstance.currentVersionId()).toBe('version-parent');
    const viewport = fixture.debugElement.query(By.directive(MeshViewport))
      .componentInstance as MeshViewport;
    expect(viewport.versionId).toBe('version-parent');
    http
      .expectOne(`/api/jobs/${jobId}/versions/version-parent/mesh`)
      .flush('o triangle\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');
    fixture.destroy();
  });

  it('過去ジョブ一覧から詳細を開き、再編集で作ったジョブだけに生成を開始する', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    const listRequest = http.expectOne('/api/jobs');
    expect(listRequest.request.headers.get('Cache-Control')).toBe('no-store');
    listRequest.flush({
      jobs: [
        {
          jobId: 'job-past-source',
          createdAt: '2026-01-01T00:00:00Z',
          readable: true,
          annotation: '過去ジョブの記録',
          currentExecutionStatus: null,
          hasAvailableResults: true,
          latestExecutionProblem: null,
        },
      ],
    });
    await fixture.whenStable();
    fixture.detectChanges();

    const root = fixture.nativeElement as HTMLElement;
    const sourceRow = root.querySelector<HTMLButtonElement>('.job-list-item');
    expect(sourceRow).toBeDefined();
    sourceRow?.click();
    const sourceInput = http.expectOne('/api/jobs/job-past-source/input');
    sourceInput.flush({ annotation: '過去ジョブの記録', inputImageUrl: null });
    http
      .expectOne('/api/jobs/job-past-source/current-version')
      .flush({ currentVersionId: 'version-source' });
    await fixture.whenStable();
    fixture.detectChanges();
    http
      .expectOne('/api/jobs/job-past-source/versions/version-source/mesh')
      .flush('o triangle\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');

    const component = fixture.componentInstance;
    expect(component.selectedJobId()).toBe('job-past-source');
    expect(component.activeArea()).toBe('details');
    expect(root.textContent).toContain('過去ジョブの記録');

    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    const startDraftFromJob = vi.spyOn(editor, 'startDraftFromJob').mockImplementation(() => {});
    const buttons = Array.from(root.querySelectorAll<HTMLButtonElement>('button'));
    const reedit = buttons.find((button) => button.textContent?.includes('確定済みマスクを再編集'));
    reedit?.click();
    expect(startDraftFromJob).toHaveBeenCalledWith('job-past-source');
    expect(component.workspaceView()).toBe('mask');

    editor.jobConfirmed.emit('job-reedited-new');
    http.expectOne('/api/jobs/job-reedited-new/input').flush({
      annotation: '編集後の入力',
      inputImageUrl: null,
    });
    const currentVersionRequest = http.expectOne('/api/jobs/job-reedited-new/current-version');
    currentVersionRequest.flush({ currentVersionId: null });
    const refreshedList = http.expectOne('/api/jobs');
    refreshedList.flush({
      jobs: [
        {
          jobId: 'job-reedited-new',
          createdAt: '2026-01-02T00:00:00Z',
          readable: true,
          annotation: '編集後の入力',
          currentExecutionStatus: null,
          hasAvailableResults: false,
          latestExecutionProblem: null,
        },
        {
          jobId: 'job-past-source',
          createdAt: '2026-01-01T00:00:00Z',
          readable: true,
          annotation: '過去ジョブの記録',
          currentExecutionStatus: null,
          hasAvailableResults: true,
          latestExecutionProblem: null,
        },
      ],
    });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(component.selectedJobId()).toBe('job-reedited-new');
    const start = buttons.find((button) => button.textContent?.includes('生成を開始'));
    expect(start?.disabled).toBe(false);
    start?.click();
    const generation = http.expectOne('/api/jobs/job-reedited-new/generation');
    expect(generation.request.method).toBe('POST');
    http.expectNone('/api/jobs/job-past-source/generation');
    const executionId = generation.request.body.executionId as string;
    generation.flush({
      executionId,
      state: 'FAILED',
      resultId: null,
      failureReason: 'test_failure',
    });
    await fixture.whenStable();
    expect(component.generationState()).toBe('FAILED');
    fixture.destroy();
  });

  it('別ジョブを選択しても生成照会を維持し、結果を元ジョブだけに反映する', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });
    const sourceJobId = 'job-generation-source';
    const otherJobId = 'job-selected-during-generation';
    const jobs = [
      {
        jobId: sourceJobId,
        createdAt: '2026-01-01T00:00:00Z',
        readable: true,
        annotation: '生成中のジョブ',
        currentExecutionStatus: null,
        hasAvailableResults: false,
        latestExecutionProblem: null,
      },
      {
        jobId: otherJobId,
        createdAt: '2026-01-02T00:00:00Z',
        readable: true,
        annotation: '別のジョブ',
        currentExecutionStatus: null,
        hasAvailableResults: false,
        latestExecutionProblem: null,
      },
    ];
    http.expectOne('/api/jobs').flush({ jobs });
    await fixture.whenStable();
    fixture.detectChanges();

    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    editor.jobConfirmed.emit(sourceJobId);
    http.expectOne('/api/jobs').flush({ jobs });
    http.expectOne(`/api/jobs/${sourceJobId}/input`).flush({
      annotation: '生成中のジョブ',
      inputImageUrl: null,
    });
    http.expectOne(`/api/jobs/${sourceJobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    const root = fixture.nativeElement as HTMLElement;
    const start = Array.from(root.querySelectorAll<HTMLButtonElement>('button')).find((button) =>
      button.textContent?.includes('生成を開始'),
    );
    start?.click();
    const post = http.expectOne(`/api/jobs/${sourceJobId}/generation`);
    const executionId = post.request.body.executionId as string;
    post.flush(
      { executionId, state: 'RUNNING', resultId: null, failureReason: null },
      { status: 202, statusText: 'Accepted' },
    );
    http.expectOne('/api/jobs').flush({ jobs });
    const query = http.expectOne(`/api/jobs/${sourceJobId}/executions/${executionId}`);

    const otherRow = Array.from(root.querySelectorAll<HTMLButtonElement>('.job-list-item')).find(
      (button) => button.textContent?.includes('別のジョブ'),
    );
    otherRow?.click();
    http.expectOne(`/api/jobs/${otherJobId}/input`).flush({
      annotation: '別のジョブ',
      inputImageUrl: null,
    });
    http.expectOne(`/api/jobs/${otherJobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedJobId()).toBe(otherJobId);
    expect(fixture.componentInstance.generationJobId()).toBe(sourceJobId);
    expect(fixture.componentInstance.generationExecutionId()).toBe(executionId);
    query.flush({
      executionId,
      state: 'SUCCEEDED',
      resultId: 'result-generation-source',
      failureReason: null,
    });
    http.expectOne('/api/jobs').flush({ jobs });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedJobId()).toBe(otherJobId);
    expect(fixture.componentInstance.currentVersionId()).toBeNull();
    expect(fixture.componentInstance.generationState()).toBe('IDLE');

    const sourceRow = Array.from(root.querySelectorAll<HTMLButtonElement>('.job-list-item')).find(
      (button) => button.textContent?.includes('生成中のジョブ'),
    );
    sourceRow?.click();
    http.expectOne(`/api/jobs/${sourceJobId}/input`).flush({
      annotation: '生成中のジョブ',
      inputImageUrl: null,
    });
    http
      .expectOne(`/api/jobs/${sourceJobId}/current-version`)
      .flush({ currentVersionId: 'result-generation-source' });
    await fixture.whenStable();
    fixture.detectChanges();
    http
      .expectOne(`/api/jobs/${sourceJobId}/versions/result-generation-source/mesh`)
      .flush('o triangle\\nv 0 0 0\\nv 1 0 0\\nv 0 1 0\\nf 1 2 3\\n');
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedJobId()).toBe(sourceJobId);
    expect(fixture.componentInstance.currentVersionId()).toBe('result-generation-source');
    expect(fixture.componentInstance.generationState()).toBe('SUCCEEDED');
    fixture.destroy();
  });
  it('生成中に再選択したジョブの古い現在版応答で完了結果を消さない', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    http.expectOne('/api/app/status').flush({
      state: 'RUNNING',
      backendAddress: 'http://127.0.0.1:49152',
      workerAddress: 'http://127.0.0.1:49153',
    });
    http.expectOne('/api/drafts/current').flush(null, { status: 204, statusText: 'No Content' });

    const sourceJobId = 'job-generation-race-source';
    const otherJobId = 'job-generation-race-other';
    const jobs = [
      {
        jobId: sourceJobId,
        createdAt: '2026-01-01T00:00:00Z',
        readable: true,
        annotation: '生成中のジョブ',
        currentExecutionStatus: null,
        hasAvailableResults: false,
        latestExecutionProblem: null,
      },
      {
        jobId: otherJobId,
        createdAt: '2026-01-02T00:00:00Z',
        readable: true,
        annotation: '別のジョブ',
        currentExecutionStatus: null,
        hasAvailableResults: false,
        latestExecutionProblem: null,
      },
    ];
    http.expectOne('/api/jobs').flush({ jobs });
    await fixture.whenStable();
    fixture.detectChanges();

    const editor = fixture.debugElement.query(By.directive(MaskEditor))
      .componentInstance as MaskEditor;
    editor.jobConfirmed.emit(sourceJobId);
    http.expectOne('/api/jobs').flush({ jobs });
    http.expectOne(`/api/jobs/${sourceJobId}/input`).flush({
      annotation: '生成中のジョブ',
      inputImageUrl: null,
    });
    http.expectOne(`/api/jobs/${sourceJobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    const root = fixture.nativeElement as HTMLElement;
    const start = Array.from(root.querySelectorAll<HTMLButtonElement>('button')).find((button) =>
      button.textContent?.includes('生成を開始'),
    );
    start?.click();
    const post = http.expectOne(`/api/jobs/${sourceJobId}/generation`);
    const executionId = post.request.body.executionId as string;
    post.flush(
      { executionId, state: 'RUNNING', resultId: null, failureReason: null },
      { status: 202, statusText: 'Accepted' },
    );
    http.expectOne('/api/jobs').flush({ jobs });
    const query = http.expectOne(`/api/jobs/${sourceJobId}/executions/${executionId}`);

    const otherRow = Array.from(root.querySelectorAll<HTMLButtonElement>('.job-list-item')).find(
      (button) => button.textContent?.includes('別のジョブ'),
    );
    otherRow?.click();
    http.expectOne(`/api/jobs/${otherJobId}/input`).flush({
      annotation: '別のジョブ',
      inputImageUrl: null,
    });
    http.expectOne(`/api/jobs/${otherJobId}/current-version`).flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    const sourceRow = Array.from(root.querySelectorAll<HTMLButtonElement>('.job-list-item')).find(
      (button) => button.textContent?.includes('生成中のジョブ'),
    );
    sourceRow?.click();
    http.expectOne(`/api/jobs/${sourceJobId}/input`).flush({
      annotation: '生成中のジョブ',
      inputImageUrl: null,
    });
    const oldCurrentVersionRead = http.expectOne(`/api/jobs/${sourceJobId}/current-version`);
    await fixture.whenStable();
    fixture.detectChanges();

    query.flush({
      executionId,
      state: 'SUCCEEDED',
      resultId: 'result-generation-race',
      failureReason: null,
    });
    http.expectOne('/api/jobs').flush({ jobs });
    await fixture.whenStable();
    fixture.detectChanges();
    http
      .expectOne(`/api/jobs/${sourceJobId}/versions/result-generation-race/mesh`)
      .flush('o triangle\\nv 0 0 0\\nv 1 0 0\\nv 0 1 0\\nf 1 2 3\\n');
    await fixture.whenStable();

    oldCurrentVersionRead.flush({ currentVersionId: null });
    await fixture.whenStable();
    fixture.detectChanges();

    expect(fixture.componentInstance.selectedJobId()).toBe(sourceJobId);
    expect(fixture.componentInstance.generationState()).toBe('SUCCEEDED');
    expect(fixture.componentInstance.currentVersionId()).toBe('result-generation-race');
    expect(fixture.componentInstance.canStartGeneration()).toBe(false);
    fixture.destroy();
  });

});
