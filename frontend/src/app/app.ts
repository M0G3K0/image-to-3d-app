import { Component, HostListener, OnDestroy, OnInit, ViewChild, signal } from '@angular/core';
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

interface JobListDisplayItem {
  jobId: string;
  createdAt: string | null;
  annotation: string | null;
  readable: boolean;
  currentExecutionStatus: string | null;
  hasAvailableResults: boolean;
  latestExecutionProblem: string | null;
}

interface JobListDisplayResponse {
  jobs: JobListDisplayItem[];
}

type GenerationState =
  | 'IDLE'
  | 'SUBMITTING'
  | 'RUNNING'
  | 'OUTCOME_UNKNOWN'
  | 'UNTRACKABLE'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED'
  | 'INTERRUPTED';

interface GenerationExecutionResponse {
  executionId: string;
  state: Exclude<GenerationState, 'IDLE' | 'SUBMITTING'>;
  resultId: string | null;
  failureReason: string | null;
}

interface GenerationSnapshot {
  jobId: string;
  executionId: string;
  state: GenerationState;
  resultId: string | null;
  failureReason: string | null;
  message: string;
}

type WorkspaceView = 'mesh' | 'mask';
type ActiveArea = 'jobs' | 'workspace' | 'details' | 'info' | 'application';

@Component({
  selector: 'app-root',
  imports: [HlmButton, MaskEditor, MeshViewport],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App implements OnInit, OnDestroy {
  @ViewChild(MaskEditor) private maskEditor?: MaskEditor;
  @ViewChild(MeshViewport) private meshViewport?: MeshViewport;

  status = signal<LocalApplicationStatus | undefined>(undefined);
  message = signal('起動状態を確認しています。');
  busy = signal(true);
  jobList = signal<JobListDisplayItem[]>([]);
  jobListState = signal<'loading' | 'ready' | 'error'>('loading');
  selectedJobId = signal<string | null>(null);
  selectedJobAnnotation = signal<string | null>(null);
  selectedJobInputImageUrl = signal<string | null>(null);
  selectedJobInputState = signal<'loading' | 'ready' | 'error'>('ready');
  currentVersionId = signal<string | null>(null);
  currentVersionState = signal<'unselected' | 'loading' | 'ready' | 'error'>('unselected');
  generationState = signal<GenerationState>('IDLE');
  generationMessage = signal<string | null>(null);
  generationExecutionId = signal<string | null>(null);
  generationJobId = signal<string | null>(null);
  historyBusy = signal(false);
  workspaceView = signal<WorkspaceView>('mesh');
  activeArea = signal<ActiveArea>('workspace');
  keyboardShortcutsVisible = signal(false);
  readonly keyboardShortcuts = KEYBOARD_SHORTCUTS;
  private selectionGeneration = 0;
  private jobListRequestGeneration = 0;
  private currentVersionRequestGeneration = 0;
  private historyRequestGeneration = 0;
  private generationPollTimer: ReturnType<typeof setTimeout> | undefined;
  private generationSnapshot: GenerationSnapshot | null = null;

  constructor(
    private readonly http: HttpClient,
    private readonly meshHistory: MeshVersionHistoryApi,
  ) {}

  ngOnInit(): void {
    this.refreshJobList();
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

  ngOnDestroy(): void {
    this.clearGenerationPoll();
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
    this.refreshJobList();
    this.openJob(jobId, 'workspace');
  }

  selectJobFromList(jobId: string, event: Event): void {
    event.stopPropagation();
    if (!this.jobList().some((job) => job.jobId === jobId)) return;
    this.openJob(jobId, 'details');
  }

  refreshJobList(): void {
    const requestGeneration = ++this.jobListRequestGeneration;
    if (this.jobListState() !== 'ready') this.jobListState.set('loading');
    this.http
      .get<JobListDisplayResponse>('/api/jobs', {
        headers: { 'Cache-Control': 'no-store' },
      })
      .subscribe({
        next: (response) => {
          if (requestGeneration !== this.jobListRequestGeneration) return;
          this.jobList.set(response.jobs);
          this.jobListState.set('ready');
        },
        error: () => {
          if (requestGeneration !== this.jobListRequestGeneration) return;
          this.jobListState.set('error');
        },
      });
  }

  formatJobCreatedAt(createdAt: string | null): string {
    if (!createdAt) return '作成日時不明';
    const value = new Date(createdAt);
    return Number.isNaN(value.getTime()) ? '作成日時不明' : value.toLocaleString();
  }

  jobListStatusLabel(job: JobListDisplayItem): string {
    if (!job.readable) return '読み取れません';
    switch (job.currentExecutionStatus) {
      case 'RUNNING':
        return '処理中';
      case 'OUTCOME_UNKNOWN':
        return '確認できない';
      case 'UNTRACKABLE':
        return '追跡不能';
    }
    switch (job.latestExecutionProblem) {
      case 'FAILED':
        return '直近の失敗';
      case 'CANCELLED':
        return '直近の中止';
      case 'INTERRUPTED':
        return '直近の中断';
    }
    return job.hasAvailableResults ? '結果あり' : '生成前';
  }

  private openJob(jobId: string, area: 'workspace' | 'details'): void {
    this.workspaceView.set('mesh');
    this.activeArea.set(area);
    const selectionGeneration = ++this.selectionGeneration;
    this.historyRequestGeneration++;
    this.historyBusy.set(false);
    this.selectedJobId.set(jobId);
    const generationSnapshot = this.generationSnapshot;
    if (generationSnapshot?.jobId === jobId) {
      this.showGenerationSnapshot(generationSnapshot);
    } else {
      this.generationState.set('IDLE');
      this.generationMessage.set(null);
    }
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

  canStartGeneration(): boolean {
    return (
      this.selectedJobInputState() === 'ready' &&
      this.currentVersionState() === 'ready' &&
      this.currentVersionId() === null &&
      !this.isGenerationPending()
    );
  }

  startGeneration(jobId: string, event: Event): void {
    event.stopPropagation();
    if (!this.canStartGeneration() || this.selectedJobId() !== jobId) return;

    this.clearGenerationPoll();
    const executionId = crypto.randomUUID();
    this.generationExecutionId.set(executionId);
    this.generationJobId.set(jobId);
    this.setGenerationSnapshot({
      jobId,
      executionId,
      state: 'SUBMITTING',
      resultId: null,
      failureReason: null,
      message: '生成の受付を確認しています。',
    });
    this.http
      .post<GenerationExecutionResponse>(
        `/api/jobs/${jobId}/generation`,
        { executionId },
        { headers: { 'Cache-Control': 'no-store' } },
      )
      .subscribe({
        next: (response) => {
          if (!this.isCurrentGeneration(jobId, executionId)) return;
          this.applyGenerationResponse(response, jobId);
          this.refreshJobList();
          if (this.isGenerationPending()) this.refreshGeneration(jobId, executionId);
        },
        error: (failure: HttpErrorResponse) => {
          if (!this.isCurrentGeneration(jobId, executionId)) return;
          this.refreshJobList();
          const reason = failure.error?.reason;
          if (failure.status === 409 && reason) {
            const state =
              reason === 'worker_busy' || reason === 'worker_rejected' ? 'FAILED' : 'IDLE';
            this.setGenerationSnapshot({
              jobId,
              executionId,
              state,
              resultId: null,
              failureReason: reason,
              message: this.generationRejectionMessage(reason),
            });
            return;
          }
          if (failure.status === 400 || failure.status === 403 || failure.status === 404) {
            this.setGenerationSnapshot({
              jobId,
              executionId,
              state: 'IDLE',
              resultId: null,
              failureReason: null,
              message: '生成を開始できませんでした。ジョブの状態と接続を確認してください。',
            });
            return;
          }
          // 応答が失われてもPOSTを再送せず、同じ実行IDを照会する。
          this.setGenerationSnapshot({
            jobId,
            executionId,
            state: 'OUTCOME_UNKNOWN',
            resultId: null,
            failureReason: null,
            message: '受付結果を確認できません。再送せず、同じ実行IDを再照会します。',
          });
          this.refreshGeneration(jobId, executionId);
        },
      });
  }
  private refreshGeneration(jobId: string, executionId: string): void {
    if (!this.isCurrentGeneration(jobId, executionId)) return;
    this.http
      .get<GenerationExecutionResponse>(`/api/jobs/${jobId}/executions/${executionId}`, {
        headers: { 'Cache-Control': 'no-store' },
      })
      .subscribe({
        next: (response) => {
          if (!this.isCurrentGeneration(jobId, executionId)) return;
          this.applyGenerationResponse(response, jobId);
          if (this.isGenerationPending()) {
            this.generationPollTimer = setTimeout(
              () => this.refreshGeneration(jobId, executionId),
              1000,
            );
          } else {
            this.refreshJobList();
          }
        },
        error: () => {
          if (!this.isCurrentGeneration(jobId, executionId)) return;
          this.setGenerationSnapshot({
            jobId,
            executionId,
            state: 'OUTCOME_UNKNOWN',
            resultId: null,
            failureReason: null,
            message: '実行状態を確認できません。再送せず、同じ実行IDを再照会します。',
          });
          this.generationPollTimer = setTimeout(
            () => this.refreshGeneration(jobId, executionId),
            1000,
          );
        },
      });
  }
  private applyGenerationResponse(response: GenerationExecutionResponse, jobId: string): void {
    this.setGenerationSnapshot({
      jobId,
      executionId: response.executionId,
      state: response.state,
      resultId: response.resultId,
      failureReason: response.failureReason,
      message: this.generationResponseMessage(response),
    });
  }

  private setGenerationSnapshot(snapshot: GenerationSnapshot): void {
    this.generationSnapshot = snapshot;
    if (this.selectedJobId() === snapshot.jobId) this.showGenerationSnapshot(snapshot);
  }

  private showGenerationSnapshot(snapshot: GenerationSnapshot): void {
    this.generationState.set(snapshot.state);
    this.generationMessage.set(snapshot.message);
    if (snapshot.state === 'SUCCEEDED' && snapshot.resultId) {
      // 完了前に始まった現在版照会が結果版を上書きしないよう無効化する。
      this.currentVersionRequestGeneration++;
      this.currentVersionId.set(snapshot.resultId);
      this.currentVersionState.set('ready');
    }
  }

  private generationResponseMessage(response: GenerationExecutionResponse): string {
    if (response.state === 'SUCCEEDED') return '生成が完了し、結果を保存しました。';
    if (response.state === 'FAILED') {
      return response.failureReason === 'worker_busy'
        ? '別の重い処理が実行中のため、生成を開始できませんでした。'
        : response.failureReason === 'worker_unavailable'
          ? 'ワーカーが利用できないため、生成を開始できませんでした。'
          : '生成に失敗しました。入力と処理状態を確認してください。';
    }
    if (response.state === 'OUTCOME_UNKNOWN' || response.state === 'UNTRACKABLE') {
      return '生成結果を確認できません。再送せず、同じ実行IDを再照会します。';
    }
    if (response.state === 'RUNNING') return '生成を実行中です。';
    return response.state === 'CANCELLED'
      ? '生成は停止を確認して中止しました。'
      : '生成は停止を確認して中断しました。';
  }
  private generationRejectionMessage(reason: string): string {
    switch (reason) {
      case 'job_execution_active':
        return 'このジョブに処理中または確認できない実行があるため、生成を開始できません。';
      case 'generation_already_completed':
        return '成功結果のあるジョブの再生成は、現在の契約では受け付けていません。';
      case 'confirmed_mask_empty':
        return '確定マスクに対象がないため、生成を開始できません。';
      case 'job_input_unavailable':
        return '確定済みの入力を読み取れないため、生成を開始できません。';
      case 'generation_workspace_unavailable':
        return '生成用の実行領域を準備できませんでした。';
      case 'worker_busy':
        return '別の重い処理が実行中のため、生成を開始できません。';
      case 'worker_unavailable':
        return 'ワーカーが利用できないため、生成を開始できません。';
      default:
        return '生成を開始できませんでした。';
    }
  }

  private isCurrentGeneration(jobId: string, executionId: string): boolean {
    return this.generationJobId() === jobId && this.generationExecutionId() === executionId;
  }

  private isGenerationPending(): boolean {
    const state = this.generationSnapshot?.state;
    return (
      state === 'SUBMITTING' ||
      state === 'RUNNING' ||
      state === 'OUTCOME_UNKNOWN' ||
      state === 'UNTRACKABLE'
    );
  }

  private clearGenerationPoll(): void {
    if (this.generationPollTimer !== undefined) {
      clearTimeout(this.generationPollTimer);
      this.generationPollTimer = undefined;
    }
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
