import { HttpErrorResponse } from '@angular/common/http';
import {
  AfterViewInit,
  Component,
  ElementRef,
  Input,
  NgZone,
  OnChanges,
  OnDestroy,
  PLATFORM_ID,
  SimpleChanges,
  ViewChild,
  inject,
  signal,
} from '@angular/core';
import { isPlatformBrowser } from '@angular/common';
import { Subscription } from 'rxjs';
import { MeshVersionApi } from './mesh-version-api';
import { CameraProjection, FixedView, MeshDisplayMode, ThreeMeshScene } from './three-mesh-scene';
import { ThreeViewportRendererFactory, ViewportRenderer } from './three-viewport-renderer';
import { ViewportCameraControls } from './viewport-camera-controls';

@Component({
  selector: 'app-mesh-viewport',
  templateUrl: './mesh-viewport.html',
  styleUrl: './mesh-viewport.scss',
})
export class MeshViewport implements AfterViewInit, OnChanges, OnDestroy {
  @Input() jobId: string | null = null;
  @Input() versionId: string | null = null;
  @ViewChild('canvas', { static: true }) private canvas!: ElementRef<HTMLCanvasElement>;

  readonly displayMode = signal<MeshDisplayMode>('shaded');
  readonly projection = signal<CameraProjection>('perspective');
  readonly gridVisible = signal(true);
  readonly message = signal('表示対象のメッシュ版が選択されていません。');
  readonly loadState = signal<'empty' | 'loading' | 'ready' | 'error'>('empty');

  private readonly platformId = inject(PLATFORM_ID);
  private readonly zone = inject(NgZone);
  private readonly api = inject(MeshVersionApi);
  private readonly rendererFactory = inject(ThreeViewportRendererFactory);
  private meshScene?: ThreeMeshScene;
  private cameraControls?: ViewportCameraControls;
  private renderer?: ViewportRenderer;
  private resizeObserver?: ResizeObserver;
  private resizeListener?: () => void;
  private loadRequest?: Subscription;
  private destroyed = false;

  ngOnChanges(_changes: SimpleChanges): void {
    if (this.meshScene) this.loadSelectedVersion();
  }

  ngAfterViewInit(): void {
    if (!isPlatformBrowser(this.platformId)) return;
    this.zone.runOutsideAngular(() => {
      try {
        this.meshScene = new ThreeMeshScene();
        this.renderer = this.rendererFactory.create(this.canvas.nativeElement);
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        this.cameraControls = new ViewportCameraControls(
          this.canvas.nativeElement,
          this.meshScene,
          () => this.loadState() === 'ready',
          () => this.render(),
        );
        this.observeSize();
        this.resize();
        // Keep continuous rendering outside Angular; event handlers request explicit renders.
        this.renderer.setAnimationLoop(() => this.render());
        this.loadSelectedVersion();
      } catch {
        this.zone.run(() => {
          this.loadState.set('error');
          this.message.set('3D表示を初期化できません。画面を再読み込みしてください。');
        });
      }
    });
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    this.loadRequest?.unsubscribe();
    this.cameraControls?.dispose();
    this.resizeObserver?.disconnect();
    if (this.resizeListener) window.removeEventListener('resize', this.resizeListener);
    this.renderer?.setAnimationLoop(null);
    this.meshScene?.dispose();
    this.renderer?.dispose();
  }

  selectDisplayMode(mode: MeshDisplayMode): void {
    this.displayMode.set(mode);
    this.meshScene?.setDisplayMode(mode);
    this.render();
  }

  setGridVisible(event: Event): void {
    const visible = (event.target as HTMLInputElement).checked;
    this.gridVisible.set(visible);
    this.meshScene?.setGridVisible(visible);
    this.render();
  }

  setProjection(projection: CameraProjection): void {
    this.projection.set(projection);
    this.meshScene?.setProjection(projection);
    this.render();
  }

  toggleProjection(): void {
    this.setProjection(this.projection() === 'perspective' ? 'orthographic' : 'perspective');
  }

  setFixedView(view: FixedView): void {
    this.meshScene?.setFixedView(view);
    this.render();
  }

  fitView(): void {
    this.meshScene?.fitView();
    this.render();
  }

  setHomeView(): void {
    this.meshScene?.setHomeView();
    this.render();
  }

  private loadSelectedVersion(): void {
    if (this.destroyed || !this.meshScene) return;
    this.loadRequest?.unsubscribe();
    this.meshScene.clearMesh();

    const jobId = this.jobId?.trim();
    const versionId = this.versionId?.trim();
    if (!jobId || !versionId) {
      this.loadState.set('empty');
      this.message.set('表示対象のメッシュ版が選択されていません。');
      this.render();
      return;
    }

    this.loadState.set('loading');
    this.message.set('メッシュを読み込んでいます。');
    this.loadRequest = this.api.getVersion(jobId, versionId).subscribe({
      next: (obj) => {
        let loadFailed = false;
        this.zone.runOutsideAngular(() => {
          try {
            this.meshScene?.loadObj(obj);
            this.meshScene?.setDisplayMode(this.displayMode());
            this.meshScene?.setGridVisible(this.gridVisible());
            this.render();
          } catch {
            this.meshScene?.clearMesh();
            loadFailed = true;
          }
        });
        this.zone.run(() => {
          if (loadFailed) {
            this.loadState.set('error');
            this.message.set('メッシュを表示できません。選択した版の内容を確認してください。');
          } else {
            this.loadState.set('ready');
            this.message.set('');
          }
        });
      },
      error: (error: unknown) => {
        this.zone.run(() => {
          if (this.destroyed) return;
          this.loadState.set('error');
          this.message.set(
            error instanceof HttpErrorResponse && error.status === 404
              ? '選択したメッシュ版が見つかりません。'
              : 'メッシュを読み込めません。選択中のジョブと版を確認してください。',
          );
          this.render();
        });
      },
    });
  }

  private observeSize(): void {
    const host = this.canvas.nativeElement.parentElement;
    if (!host) return;
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(host);
    } else {
      this.resizeListener = () => this.resize();
      window.addEventListener('resize', this.resizeListener);
    }
  }

  private resize(): void {
    if (!this.renderer || !this.meshScene) return;
    const host = this.canvas.nativeElement.parentElement;
    const width = Math.max(host?.clientWidth ?? 0, 1);
    const height = Math.max(host?.clientHeight ?? 0, 1);
    this.renderer.setSize(width, height, false);
    this.meshScene.setViewportSize(width, height);
    this.render();
  }

  private render(): void {
    if (!this.renderer || !this.meshScene) return;
    this.zone.runOutsideAngular(() =>
      this.renderer?.render(this.meshScene!.scene, this.meshScene!.camera),
    );
  }
}
