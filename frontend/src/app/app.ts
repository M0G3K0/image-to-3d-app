import { Component, HostListener, OnInit, ViewChild, signal } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { HlmButton } from '@spartan-ng/helm/button';
import { MaskEditor } from './mask-editor/mask-editor';
import { MeshViewport } from './mesh-viewport/mesh-viewport';
import { MeshVersionHistoryApi } from './mesh-viewport/mesh-version-history-api';
import {
  KEYBOARD_SHORTCUTS,
  KeyboardShortcutAction,
  KeyboardShortcutScope,
  resolveKeyboardShortcut,
} from './keyboard-shortcuts/keyboard-shortcuts';

interface LocalApplicationStatus {
  state: string;
  backendAddress: string;
  workerAddress: string;
}

interface ShutdownResponse {
  state: 'STOPPED' | 'CONFIRMATION_UNKNOWN';
}

interface JobInputDisplayResponse {
  annotation: string | null;
  inputImageUrl: string | null;
}

type WorkspaceView = 'mesh' | 'mask';
type ActiveArea = 'jobs' | 'workspace' | 'details' | 'info' | 'application';

@Component({
  selector: 'app-root',
  imports: [HlmButton, MaskEditor, MeshViewport],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App implements OnInit {
  @ViewChild(MaskEditor) private maskEditor?: MaskEditor;
  @ViewChild(MeshViewport) private meshViewport?: MeshViewport;

  status = signal<LocalApplicationStatus | undefined>(undefined);
  message = signal('起動状態を確認しています。');
  busy = signal(true);
  selectedJobId = signal<string | null>(null);
  selectedJobAnnotation = signal<string | null>(null);
  selectedJobInputImageUrl = signal<string | null>(null);
  selectedJobInputState = signal<'loading' | 'ready' | 'error'>('ready');
  currentVersionId = signal<string | null>(null);
  currentVersionState = signal<'unselected' | 'loading' | 'ready' | 'error'>('unselected');
  historyBusy = signal(false);
  workspaceView = signal<WorkspaceView>('mesh');
  activeArea = signal<ActiveArea>('workspace');
  keyboardShortcutsVisible = signal(false);
  readonly keyboardShortcuts = KEYBOARD_SHORTCUTS;
  private selectionGeneration = 0;
  private currentVersionRequestGeneration = 0;
  private historyRequestGeneration = 0;

  constructor(
    private readonly http: HttpClient,
    private readonly meshHistory: MeshVersionHistoryApi,
  ) {}

  ngOnInit(): void {
    this.http.get<LocalApplicationStatus>('/api/app/status').subscribe({
      next: (status) => {
        this.status.set(status);
        this.message.set('画面・バックエンド・ワーカーを起動しました。');
        this.busy.set(false);
      },
      error: () => {
        this.message.set('起動状態を確認できません。ランチャーの表示を確認してください。');
        this.busy.set(false);
      },
    });
  }

  showMeshView(): void {
    this.workspaceView.set('mesh');
    this.activeArea.set('application');
  }

  showMaskView(): void {
    this.workspaceView.set('mask');
    this.activeArea.set('application');
  }

  setActiveArea(area: ActiveArea): void {
    this.activeArea.set(area);
  }

  onJobConfirmed(jobId: string): void {
    this.workspaceView.set('mesh');
    this.activeArea.set('workspace');
    const selectionGeneration = ++this.selectionGeneration;
    this.historyRequestGeneration++;
    this.historyBusy.set(false);
    this.selectedJobId.set(jobId);
    this.selectedJobAnnotation.set(null);
    this.selectedJobInputImageUrl.set(null);
    this.selectedJobInputState.set('loading');
    this.http.get<JobInputDisplayResponse>(`/api/jobs/${jobId}/input`).subscribe({
      next: (input) => {
        if (selectionGeneration !== this.selectionGeneration) return;
        this.selectedJobAnnotation.set(input.annotation);
        this.selectedJobInputImageUrl.set(input.inputImageUrl);
        this.selectedJobInputState.set('ready');
      },
      error: () => {
        if (selectionGeneration !== this.selectionGeneration) return;
        this.selectedJobInputState.set('error');
      },
    });
    this.currentVersionId.set(null);
    this.currentVersionState.set('loading');
    const requestGeneration = ++this.currentVersionRequestGeneration;
    this.meshHistory.getCurrentVersion(jobId).subscribe({
      next: (result) => {
        if (
          selectionGeneration !== this.selectionGeneration ||
          requestGeneration !== this.currentVersionRequestGeneration
        )
          return;
        this.currentVersionId.set(result.currentVersionId);
        this.currentVersionState.set('ready');
        this.message.set(
          result.currentVersionId
            ? `ジョブ ${jobId} の現在版を読み込みました。`
            : `ジョブ ${jobId} を選択しました。まだメッシュ版はありません。`,
        );
      },
      error: () => {
        if (
          selectionGeneration !== this.selectionGeneration ||
          requestGeneration !== this.currentVersionRequestGeneration
        )
          return;
        this.currentVersionId.set(null);
        this.currentVersionState.set('error');
        this.message.set(`ジョブ ${jobId} は選択されていますが、現在版を確認できません。`);
      },
    });
  }

  startMaskReedit(jobId: string, event: Event): void {
    event.stopPropagation();
    this.maskEditor?.startDraftFromJob(jobId);
    this.workspaceView.set('mask');
    this.activeArea.set('workspace');
  }

  toggleKeyboardShortcuts(): void {
    this.keyboardShortcutsVisible.update((visible) => !visible);
  }

  shortcutScopeLabel(scope: KeyboardShortcutScope): string {
    switch (scope) {
      case 'application':
        return 'アプリ全体';
      case 'mask-editor':
        return 'マスク編集中';
      case 'viewport':
        return '3D表示中';
    }
  }

  @HostListener('window:keydown', ['$event'])
  handleGlobalKeydown(event: KeyboardEvent): void {
    const action = resolveKeyboardShortcut(event, {
      activeArea: this.activeArea(),
      workspaceView: this.workspaceView(),
    });
    if (!action || !this.runShortcut(action)) return;
    event.preventDefault();
  }

  private runShortcut(action: KeyboardShortcutAction): boolean {
    if (action === 'toggle-shortcuts') {
      this.toggleKeyboardShortcuts();
      return true;
    }
    if (action === 'mask-undo') {
      if (!this.maskEditor?.undoAvailable) return false;
      this.maskEditor.undo();
      return true;
    }
    if (action === 'mask-redo') {
      if (!this.maskEditor?.redoAvailable) return false;
      this.maskEditor.redo();
      return true;
    }
    if (action === 'mesh-undo') return this.handleMeshHistoryShortcut('undo');
    if (action === 'mesh-redo') return this.handleMeshHistoryShortcut('redo');
    if (!this.meshViewport || this.meshViewport.loadState() !== 'ready') return false;

    switch (action) {
      case 'view-front':
        this.meshViewport.setFixedView('front');
        return true;
      case 'view-back':
        this.meshViewport.setFixedView('back');
        return true;
      case 'view-left':
        this.meshViewport.setFixedView('left');
        return true;
      case 'view-right':
        this.meshViewport.setFixedView('right');
        return true;
      case 'view-top':
        this.meshViewport.setFixedView('top');
        return true;
      case 'view-bottom':
        this.meshViewport.setFixedView('bottom');
        return true;
      case 'view-fit':
        this.meshViewport.fitView();
        return true;
      case 'view-home':
        this.meshViewport.setHomeView();
        return true;
      case 'toggle-projection':
        this.meshViewport.toggleProjection();
        return true;
    }
    return false;
  }

  private handleMeshHistoryShortcut(action: 'undo' | 'redo'): true {
    const jobId = this.selectedJobId();
    if (!jobId) {
      this.message.set('メッシュ版履歴を操作するジョブが選択されていません。');
      return true;
    }
    if (this.historyBusy()) return true;

    const selectionGeneration = this.selectionGeneration;
    const historyRequestGeneration = ++this.historyRequestGeneration;
    // 移動開始前の現在版照会が、移動後の結果を上書きしないようにする。
    this.currentVersionRequestGeneration++;
    this.historyBusy.set(true);
    this.message.set(
      action === 'undo' ? 'メッシュ版を元に戻しています。' : 'メッシュ版をやり直しています。',
    );
    const operation =
      action === 'undo' ? this.meshHistory.undo(jobId) : this.meshHistory.redo(jobId);
    operation.subscribe({
      next: (result) => {
        if (
          selectionGeneration !== this.selectionGeneration ||
          historyRequestGeneration !== this.historyRequestGeneration
        )
          return;
        this.currentVersionId.set(result.currentVersionId);
        this.currentVersionState.set('ready');
        this.historyBusy.set(false);
        this.message.set(
          action === 'undo' ? 'メッシュ版を元に戻しました。' : 'メッシュ版をやり直しました。',
        );
      },
      error: (failure: unknown) => {
        if (
          selectionGeneration !== this.selectionGeneration ||
          historyRequestGeneration !== this.historyRequestGeneration
        )
          return;
        if (failure instanceof HttpErrorResponse && failure.status === 409) {
          this.historyBusy.set(false);
          this.message.set(this.historyConflictMessage(failure.error?.reason, action));
          return;
        }
        // 応答が失われても移動は確定している場合があるため、非冪等な操作を再送せず
        // 保存済みの現在位置を読み直す。
        const requestGeneration = ++this.currentVersionRequestGeneration;
        this.meshHistory.getCurrentVersion(jobId).subscribe({
          next: (result) => {
            if (
              selectionGeneration !== this.selectionGeneration ||
              historyRequestGeneration !== this.historyRequestGeneration ||
              requestGeneration !== this.currentVersionRequestGeneration
            )
              return;
            this.currentVersionId.set(result.currentVersionId);
            this.currentVersionState.set('ready');
            this.historyBusy.set(false);
            this.message.set('履歴操作の応答を確認できません。保存済みの現在版を再照会しました。');
          },
          error: () => {
            if (
              selectionGeneration !== this.selectionGeneration ||
              historyRequestGeneration !== this.historyRequestGeneration ||
              requestGeneration !== this.currentVersionRequestGeneration
            )
              return;
            this.currentVersionId.set(null);
            this.currentVersionState.set('error');
            this.historyBusy.set(false);
            this.message.set(
              '履歴操作の応答と現在版を確認できません。操作を繰り返さず、再照会してください。',
            );
          },
        });
      },
    });
    return true;
  }

  private historyConflictMessage(reason: unknown, action: 'undo' | 'redo'): string {
    if (reason === 'no_current_version') return '現在のメッシュ版がありません。';
    if (reason === 'no_undo_candidate') return 'これ以上戻せるメッシュ版はありません。';
    if (reason === 'no_redo_candidate') return 'やり直せるメッシュ版はありません。';
    if (reason === 'redo_parent_mismatch')
      return '現在のメッシュ版が変わったため、やり直せません。';
    return action === 'undo' ? 'メッシュ版を戻せません。' : 'メッシュ版をやり直せません。';
  }

  requestShutdown(): void {
    this.busy.set(true);
    this.message.set('終了を要求し、ワーカーの停止を確認しています。');
    this.http.post<ShutdownResponse>('/api/app/shutdown', {}).subscribe({
      next: (result) => {
        this.message.set(
          result.state === 'STOPPED'
            ? 'ワーカーの停止を確認しました。アプリ本体の終了確認中です。ランチャーの表示で最終結果を確認してください。'
            : 'ワーカーの停止確認不能です。ランチャーの表示で終了結果を確認してください。',
        );
      },
      error: () => {
        this.message.set('終了結果を確認できません。ランチャーの表示を確認してください。');
        this.busy.set(false);
      },
    });
  }
}
