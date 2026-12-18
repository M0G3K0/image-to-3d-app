import { Component, HostListener, OnInit, ViewChild, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { HlmButton } from '@spartan-ng/helm/button';
import { MaskEditor } from './mask-editor/mask-editor';
import { MeshViewport } from './mesh-viewport/mesh-viewport';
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
  workspaceView = signal<WorkspaceView>('mesh');
  activeArea = signal<ActiveArea>('workspace');
  keyboardShortcutsVisible = signal(false);
  readonly keyboardShortcuts = KEYBOARD_SHORTCUTS;

  constructor(private readonly http: HttpClient) {}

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
    this.activeArea.set('workspace');
  }

  showMaskView(): void {
    this.workspaceView.set('mask');
    this.activeArea.set('workspace');
  }

  setActiveArea(area: ActiveArea): void {
    this.activeArea.set(area);
  }

  toggleKeyboardShortcuts(): void {
    this.keyboardShortcutsVisible.update((visible) => !visible);
    this.activeArea.set('info');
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
    const label = action === 'undo' ? '元に戻す' : 'やり直す';
    this.message.set(
      `メッシュ版履歴の「${label}」キーは割り当て済みですが、API接続は後続 #360 で行います。`,
    );
    return true;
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
