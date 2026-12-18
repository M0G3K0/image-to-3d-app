import { Component, OnInit, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { HlmButton } from '@spartan-ng/helm/button';
import { MaskEditor } from './mask-editor/mask-editor';
import { MeshViewport } from './mesh-viewport/mesh-viewport';

interface LocalApplicationStatus {
  state: string;
  backendAddress: string;
  workerAddress: string;
}

interface ShutdownResponse {
  state: 'STOPPED' | 'CONFIRMATION_UNKNOWN';
}

type WorkspaceView = 'mesh' | 'mask';
type ActiveArea = 'jobs' | 'workspace' | 'details';

@Component({
  selector: 'app-root',
  imports: [HlmButton, MaskEditor, MeshViewport],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App implements OnInit {
  status = signal<LocalApplicationStatus | undefined>(undefined);
  message = signal('起動状態を確認しています。');
  busy = signal(true);
  workspaceView = signal<WorkspaceView>('mesh');
  activeArea = signal<ActiveArea>('workspace');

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
