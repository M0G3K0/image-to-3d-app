import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ThreeViewportRendererFactory, ViewportRenderer } from './three-viewport-renderer';
import { MeshViewport } from './mesh-viewport';

const testObj = 'o triangle\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n';

describe('MeshViewport', () => {
  let http: HttpTestingController;
  let renderer: ViewportRenderer;
  let fixture: ComponentFixture<MeshViewport> | undefined;

  beforeEach(() => {
    renderer = {
      setPixelRatio: vi.fn(),
      setSize: vi.fn(),
      setAnimationLoop: vi.fn(),
      render: vi.fn(),
      dispose: vi.fn(),
    };
    TestBed.configureTestingModule({
      imports: [MeshViewport],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ThreeViewportRendererFactory, useValue: { create: vi.fn(() => renderer) } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    fixture?.destroy();
    http.verify();
  });

  it('陰影を既定として表示操作を提供し、部品破棄時に描画資源を解放する', () => {
    fixture = TestBed.createComponent(MeshViewport);
    fixture.detectChanges();

    const buttons = Array.from(
      fixture.nativeElement.querySelectorAll('[aria-label="メッシュ表示方式"] button'),
    ) as HTMLButtonElement[];
    expect(buttons.map((button) => button.textContent?.trim())).toEqual([
      '陰影',
      '陰影＋ワイヤー',
      'ワイヤーのみ',
    ]);
    expect(buttons[0].getAttribute('aria-pressed')).toBe('true');
    expect(fixture.nativeElement.querySelector('input[type="checkbox"]').checked).toBe(true);
    expect(
      fixture.nativeElement.querySelectorAll('[aria-label="視点操作"] button:disabled'),
    ).toHaveLength(8);
    expect(
      fixture.nativeElement.querySelectorAll('[aria-label="投影"] button:disabled'),
    ).toHaveLength(2);
    expect(fixture.nativeElement.textContent).toContain(
      '表示対象のメッシュ版が選択されていません。',
    );
    http.expectNone('/api/jobs/job/versions/version/mesh');

    buttons[1].click();
    fixture.detectChanges();
    expect(buttons[1].getAttribute('aria-pressed')).toBe('true');
    buttons[2].click();
    fixture.detectChanges();
    expect(buttons[2].getAttribute('aria-pressed')).toBe('true');
    const gridToggle = fixture.nativeElement.querySelector(
      'input[type="checkbox"]',
    ) as HTMLInputElement;
    gridToggle.click();
    fixture.detectChanges();
    expect(fixture.componentInstance.gridVisible()).toBe(false);
    fixture.destroy();
    expect(renderer.setAnimationLoop).toHaveBeenLastCalledWith(null);
    expect(renderer.dispose).toHaveBeenCalledOnce();
    fixture = undefined;
  });

  it('指定したジョブと版のOBJを読み込み、表示できる', () => {
    fixture = TestBed.createComponent(MeshViewport);
    fixture.componentRef.setInput('jobId', 'job-a');
    fixture.componentRef.setInput('versionId', 'version-b');
    fixture.detectChanges();
    const request = http.expectOne('/api/jobs/job-a/versions/version-b/mesh');
    expect(request.request.method).toBe('GET');
    request.flush(testObj);
    fixture.detectChanges();

    expect(fixture.componentInstance.loadState()).toBe('ready');
    expect(fixture.nativeElement.textContent).not.toContain('読み込めません');
    expect(renderer.render).toHaveBeenCalled();
    expect(
      fixture.nativeElement.querySelectorAll('[aria-label="視点操作"] button:not(:disabled)'),
    ).toHaveLength(8);
    expect(
      fixture.nativeElement.querySelectorAll('[aria-label="投影"] button:not(:disabled)'),
    ).toHaveLength(2);
  });

  it('定点・フィット・ホームと投影のボタンを同じビューポートで提供する', () => {
    fixture = TestBed.createComponent(MeshViewport);
    fixture.componentRef.setInput('jobId', 'job-a');
    fixture.componentRef.setInput('versionId', 'version-b');
    fixture.detectChanges();
    http.expectOne('/api/jobs/job-a/versions/version-b/mesh').flush(testObj);
    fixture.detectChanges();

    const cameraControls = fixture.nativeElement.querySelector(
      '[aria-label="視点操作"]',
    ) as HTMLElement;
    const buttons = Array.from(cameraControls.querySelectorAll('button')) as HTMLButtonElement[];
    expect(buttons.map((button) => button.textContent?.trim())).toEqual([
      '正面',
      '背面',
      '左',
      '右',
      '上面',
      '下面',
      'フィット',
      'ホーム',
    ]);
    buttons.forEach((button) => button.click());
    fixture.detectChanges();

    const projectionButtons = Array.from(
      fixture.nativeElement.querySelectorAll('[aria-label="投影"] button'),
    ) as HTMLButtonElement[];
    expect(projectionButtons.map((button) => button.textContent?.trim())).toEqual([
      '透視投影',
      '正射影',
    ]);
    expect(projectionButtons[0].getAttribute('aria-pressed')).toBe('true');
    projectionButtons[1].click();
    fixture.detectChanges();
    expect(fixture.componentInstance.projection()).toBe('orthographic');
    expect(projectionButtons[1].getAttribute('aria-pressed')).toBe('true');
    projectionButtons[0].click();
    fixture.detectChanges();
    expect(fixture.componentInstance.projection()).toBe('perspective');
  });

  it('存在しないメッシュ版は説明付きの空状態として扱う', () => {
    fixture = TestBed.createComponent(MeshViewport);
    fixture.componentRef.setInput('jobId', 'job-a');
    fixture.componentRef.setInput('versionId', 'missing-version');
    fixture.detectChanges();
    http
      .expectOne('/api/jobs/job-a/versions/missing-version/mesh')
      .flush({ error: 'Not Found' }, { status: 404, statusText: 'Not Found' });
    fixture.detectChanges();

    expect(fixture.componentInstance.loadState()).toBe('error');
    expect(fixture.nativeElement.textContent).toContain('選択したメッシュ版が見つかりません。');
  });

  it('読み込んだOBJに面がない場合も画面全体を停止せず説明する', () => {
    fixture = TestBed.createComponent(MeshViewport);
    fixture.componentRef.setInput('jobId', 'job-a');
    fixture.componentRef.setInput('versionId', 'version-c');
    fixture.detectChanges();
    http.expectOne('/api/jobs/job-a/versions/version-c/mesh').flush('v 0 0 0\n');
    fixture.detectChanges();

    expect(fixture.componentInstance.loadState()).toBe('error');
    expect(fixture.nativeElement.textContent).toContain('メッシュを表示できません。');
    expect(fixture.nativeElement.querySelector('button')).not.toBeNull();
  });
});
