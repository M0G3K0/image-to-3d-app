import { CommonModule } from '@angular/common';
import {
  ChangeDetectorRef,
  Component,
  ElementRef,
  EventEmitter,
  OnDestroy,
  Output,
  ViewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { decode as decodePng, encode as encodePng } from 'fast-png';
import { HttpErrorResponse } from '@angular/common/http';
import { MaskCandidateResponse, MaskEditorApi, MaskPoint } from './mask-editor-api';
import {
  ImageImportError,
  ImageImportService,
  MAX_IMAGE_FILE_BYTES,
  MAX_IMAGE_PIXELS,
  PreparedDraftImage,
} from './image-import';

type MaskTool = 'candidate-include' | 'candidate-exclude' | 'brush-add' | 'brush-remove';
type OverlayView = 'edited' | 'candidate';

const CURRENT_DRAFT_KEY = 'image-to-3d.mask-editor.current-draft';
const MAX_HISTORY_ENTRIES = 8;
const CANDIDATE_POLL_INTERVAL_MS = 500;
const MAX_CANDIDATE_POLLS = 40;
const MAX_ANNOTATION_CODE_POINTS = 500;

@Component({
  selector: 'app-mask-editor',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './mask-editor.html',
  styleUrl: './mask-editor.scss',
})
export class MaskEditor implements OnDestroy {
  @Output() readonly jobConfirmed = new EventEmitter<string>();
  @ViewChild('editedCanvas') private editedCanvas?: ElementRef<HTMLCanvasElement>;
  @ViewChild('candidateCanvas') private candidateCanvas?: ElementRef<HTMLCanvasElement>;

  draftId = '';
  imageUrl = '';
  width = 0;
  height = 0;
  zoom = 1;
  overlayOpacity = 0.5;
  brushSize = 24;
  tool: MaskTool = 'candidate-include';
  overlayView: OverlayView = 'edited';
  message = 'PNG、JPEG、WebPの画像を選択してください。';
  candidateMessage = '';
  animatedImageNotice = false;
  importing = false;
  loading = false;
  maskStateReady = false;
  saving = false;
  confirming = false;
  confirmationUncertain = false;
  dirty = false;
  candidatePending = false;
  candidateAvailable = false;
  candidateExecutionId = '';
  cleanupPending = false;
  retryableDraftId = '';
  annotation = '';
  annotationReady = false;
  annotationLoading = false;
  annotationSaving = false;
  annotationDirty = false;
  annotationMessage = '';

  private objectUrl = '';
  private inputImageBlob: Blob | undefined;
  private pixels: Uint8Array<ArrayBufferLike> = new Uint8Array();
  private candidatePixels = new Uint8Array();
  private includePoints: MaskPoint[] = [];
  private excludePoints: MaskPoint[] = [];
  private undoHistory: Uint8Array[] = [];
  private redoHistory: Uint8Array[] = [];
  private strokeBefore: Uint8Array | undefined;
  private lastStrokePoint: MaskPoint | undefined;
  private candidateTimer: ReturnType<typeof setTimeout> | undefined;
  private draftLoadGeneration = 0;
  private draftSelectionGeneration = 0;
  private candidateGeneration = 0;
  private pendingConfirmationDraftId = '';
  private pendingConfirmationMask: Blob | undefined;

  constructor(
    private readonly api: MaskEditorApi,
    private readonly imageImport: ImageImportService,
    private readonly changeDetector: ChangeDetectorRef,
  ) {
    this.restoreLastDraft();
  }

  ngOnDestroy(): void {
    if (this.objectUrl) URL.revokeObjectURL(this.objectUrl);
    if (this.candidateTimer) clearTimeout(this.candidateTimer);
  }

  get maxFileBytes(): number {
    return MAX_IMAGE_FILE_BYTES;
  }

  get undoAvailable(): boolean {
    return (
      this.maskStateReady &&
      this.undoHistory.length > 0 &&
      !this.strokeBefore &&
      !this.importing &&
      !this.saving &&
      !this.confirming &&
      !this.confirmationUncertain
    );
  }

  get redoAvailable(): boolean {
    return (
      this.maskStateReady &&
      this.redoHistory.length > 0 &&
      !this.strokeBefore &&
      !this.importing &&
      !this.saving &&
      !this.confirming &&
      !this.confirmationUncertain
    );
  }

  get canConfirm(): boolean {
    return (
      Boolean(this.draftId) &&
      this.maskStateReady &&
      this.annotationReady &&
      !this.annotationDirty &&
      !this.annotationSaving &&
      this.hasNonEmptyMask() &&
      !this.dirty &&
      !this.saving &&
      !this.importing &&
      !this.confirming &&
      !this.confirmationUncertain
    );
  }

  get baseWidth(): number {
    return this.width > 0 ? Math.min(800, this.width) : 0;
  }

  get baseHeight(): number {
    return this.width > 0 ? (this.height * this.baseWidth) / this.width : 0;
  }

  get stageWidth(): number {
    return this.baseWidth * this.zoom;
  }

  get stageHeight(): number {
    return this.baseHeight * this.zoom;
  }

  get annotationLength(): number {
    return Array.from(this.annotation).length;
  }

  updateAnnotation(value: string): void {
    if (!this.draftId || !this.annotationReady || this.confirming || this.confirmationUncertain)
      return;
    if (Array.from(value).length > MAX_ANNOTATION_CODE_POINTS) {
      this.annotationMessage = `説明は${MAX_ANNOTATION_CODE_POINTS}文字以内で入力してください。`;
      this.notifyChange();
      return;
    }
    this.annotation = value;
    this.annotationDirty = true;
    this.annotationMessage = '説明を下書きへ保存しています。';
    this.persistAnnotation();
  }

  retryAnnotationLoad(): void {
    if (!this.draftId || this.annotationLoading || this.confirming) return;
    this.loadAnnotation(this.draftId, this.draftLoadGeneration);
  }

  retrySaveAnnotation(): void {
    if (!this.draftId || !this.annotationReady || !this.annotationDirty || this.annotationSaving)
      return;
    this.persistAnnotation();
  }

  async onFileSelected(event: Event): Promise<void> {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    if (
      this.importing ||
      this.dirty ||
      this.annotationDirty ||
      this.annotationSaving ||
      this.confirming ||
      this.confirmationUncertain
    ) {
      this.message = this.confirmationUncertain
        ? '確定結果を確認するまで画像を切り替えられません。'
        : '未保存のマスクまたは説明を再保存してから画像を切り替えてください。';
      this.notifyChange();
      return;
    }
    this.importing = true;
    this.message = '画像の形式、寸法、向きを確認しています。';
    try {
      const prepared = await this.imageImport.prepare(file);
      this.createDraft(prepared);
    } catch (failure) {
      this.message = this.imageImportFailureMessage(failure);
      this.importing = false;
      this.notifyChange();
    }
  }

  startDraftFromJob(jobId: string): void {
    if (
      !jobId ||
      this.importing ||
      this.loading ||
      this.saving ||
      this.dirty ||
      this.annotationDirty ||
      this.annotationSaving ||
      this.confirming ||
      this.confirmationUncertain ||
      this.candidatePending ||
      this.strokeBefore
    ) {
      this.message = this.confirmationUncertain
        ? '確定結果を確認するまで別の下書きを開けません。'
        : '未保存の編集または処理中の操作があるため、再編集を始められません。';
      this.notifyChange();
      return;
    }

    this.importing = true;
    this.message = '確定済みマスクと入力画像を編集用下書きへ複製しています。';
    this.api.createDraftFromJob(jobId).subscribe({
      next: (created) => {
        this.draftSelectionGeneration++;
        localStorage.setItem(CURRENT_DRAFT_KEY, created.draftId);
        this.importing = false;
        this.openDraft(created.draftId);
        this.notifyChange();
      },
      error: (failure: HttpErrorResponse) => {
        this.importing = false;
        this.message = this.reeditFailureMessage(failure);
        this.notifyChange();
      },
    });
  }

  private reeditFailureMessage(failure: HttpErrorResponse): string {
    const reason = failure.error?.reason;
    if (failure.status === 409) {
      if (reason === 'job_execution_active') {
        return '処理中または停止・結果が確認できないため、このジョブから再編集できません。';
      }
      if (reason === 'job_execution_state_unavailable') {
        return '処理状態を一意に確認できないため、このジョブから再編集できません。';
      }
      if (reason === 'source_input_unavailable') {
        return '元画像または確定マスクを読み取れないため、再編集用コピーを作れません。';
      }
    }
    if (failure.status === 404) {
      return 'コピー元ジョブが見つかりません。ジョブを選び直してください。';
    }
    return '再編集用の下書きを作れませんでした。コピー元のジョブは変更していません。';
  }

  private restoredMaskMessage(maskState: string | null, lostEdits: string | null): string {
    if (maskState === 'confirmed_copy') {
      return '確定済みマスクの編集用コピーを開きました。必要な修正を加えてください。';
    }
    if (lostEdits === 'true') {
      return '保存済みマスクを復元しました。保存後の編集が失われた可能性があります。';
    }
    return '保存済みマスクを復元しました。';
  }

  selectTool(tool: MaskTool): void {
    if (
      !this.maskStateReady ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain ||
      (tool.startsWith('candidate-') && this.candidatePending)
    )
      return;
    this.tool = tool;
  }

  setZoom(value: string): void {
    this.zoom = Number(value);
  }

  setOpacity(value: string): void {
    this.overlayOpacity = Number(value) / 100;
    this.renderOverlays();
  }

  setBrushSize(value: string): void {
    this.brushSize = Number(value);
  }

  startPointer(event: PointerEvent): void {
    if (
      !this.draftId ||
      !this.maskStateReady ||
      !this.annotationReady ||
      this.annotationDirty ||
      this.annotationSaving ||
      this.loading ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain
    )
      return;
    const point = this.imagePoint(event);
    if (!point) return;
    if (this.tool === 'candidate-include' || this.tool === 'candidate-exclude') {
      if (this.candidatePending) return;
      if (this.tool === 'candidate-include') this.includePoints = [...this.includePoints, point];
      else this.excludePoints = [...this.excludePoints, point];
      this.requestCandidate();
      return;
    }
    this.strokeBefore = this.pixels.slice();
    this.lastStrokePoint = point;
    this.stamp(point, this.tool === 'brush-add' ? 255 : 0);
    (event.currentTarget as HTMLCanvasElement).setPointerCapture?.(event.pointerId);
    event.preventDefault();
    this.renderOverlays();
  }

  movePointer(event: PointerEvent): void {
    if (!this.strokeBefore || !this.lastStrokePoint) return;
    const point = this.imagePoint(event);
    if (!point) return;
    this.paintSegment(this.lastStrokePoint, point, this.tool === 'brush-add' ? 255 : 0);
    this.lastStrokePoint = point;
    event.preventDefault();
    this.renderOverlays();
  }

  finishPointer(event: PointerEvent): void {
    if (!this.strokeBefore) return;
    const before = this.strokeBefore;
    this.strokeBefore = undefined;
    this.lastStrokePoint = undefined;
    if (!this.samePixels(before, this.pixels)) {
      this.rememberUndo(before);
      this.redoHistory = [];
      this.persistMask();
    }
    (event.currentTarget as HTMLCanvasElement).releasePointerCapture?.(event.pointerId);
  }

  clearMask(): void {
    if (!this.maskStateReady) return;
    this.replaceMask(new Uint8Array(this.width * this.height));
  }

  selectAll(): void {
    if (!this.maskStateReady) return;
    this.replaceMask(new Uint8Array(this.width * this.height).fill(255));
  }

  undo(): void {
    if (
      !this.maskStateReady ||
      this.strokeBefore ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain
    )
      return;
    const previous = this.undoHistory.pop();
    if (!previous) return;
    this.redoHistory.push(this.encodeMask(this.pixels));
    this.setPixels(this.decodeMask(previous));
    this.persistMask();
  }

  redo(): void {
    if (
      !this.maskStateReady ||
      this.strokeBefore ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain
    )
      return;
    const next = this.redoHistory.pop();
    if (!next) return;
    this.rememberUndo(this.pixels);
    this.setPixels(this.decodeMask(next));
    this.persistMask();
  }

  adoptCandidate(): void {
    if (
      !this.maskStateReady ||
      !this.candidateAvailable ||
      !this.candidatePixels.length ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain
    )
      return;
    this.rememberUndo(this.pixels);
    this.redoHistory = [];
    this.overlayView = 'edited';
    this.setPixels(this.candidatePixels.slice());
    this.candidateAvailable = false;
    this.candidateMessage = '候補を一つの編集として採用しました。';
    this.persistMask();
  }

  showCandidate(): void {
    if (this.candidateAvailable) {
      this.overlayView = 'candidate';
      this.renderOverlays();
    }
  }

  showEditedMask(): void {
    this.overlayView = 'edited';
    this.renderOverlays();
  }

  retryCandidateInquiry(): void {
    if (
      !this.maskStateReady ||
      !this.draftId ||
      !this.candidateExecutionId ||
      this.candidatePending
    )
      return;
    this.candidatePending = true;
    this.inquireCandidate(this.draftId, this.candidateExecutionId, 0, this.candidateGeneration);
    this.notifyChange();
  }

  confirmMask(): void {
    if (
      !this.draftId ||
      !this.maskStateReady ||
      this.importing ||
      this.saving ||
      this.dirty ||
      this.confirming ||
      this.confirmationUncertain
    )
      return;
    if (!this.hasNonEmptyMask()) {
      this.message = 'マスクが空です。範囲を選択してから確定してください。';
      return;
    }
    this.pendingConfirmationDraftId = this.draftId;
    this.pendingConfirmationMask = this.encodeMaskBlob(this.pixels);
    this.submitConfirmation(this.pendingConfirmationDraftId, this.pendingConfirmationMask);
  }

  retryConfirmation(): void {
    if (
      !this.confirmationUncertain ||
      !this.pendingConfirmationDraftId ||
      !this.pendingConfirmationMask ||
      this.confirming
    )
      return;
    this.submitConfirmation(this.pendingConfirmationDraftId, this.pendingConfirmationMask);
  }

  private submitConfirmation(draftId: string, maskPng: Blob): void {
    this.confirming = true;
    this.message = this.confirmationUncertain
      ? '同じ下書きと確定マスクで、確定結果を再確認しています。'
      : '確定マスクをジョブ入力へ登録しています。';
    this.api.confirm(draftId, maskPng).subscribe({
      next: (result) => {
        this.confirming = false;
        this.confirmationUncertain = false;
        this.pendingConfirmationDraftId = '';
        this.pendingConfirmationMask = undefined;
        this.cleanupPending = result.cleanupPending;
        localStorage.removeItem(CURRENT_DRAFT_KEY);
        this.draftId = '';
        this.annotation = '';
        this.annotationReady = false;
        this.annotationDirty = false;
        this.message = result.cleanupPending
          ? `ジョブ ${result.jobId} を作成しました。下書きの後片付けは次回要求時に再試行されます。`
          : `ジョブ ${result.jobId} を作成し、確定しました。`;
        this.jobConfirmed.emit(result.jobId);
        this.notifyChange();
      },
      error: (failure: HttpErrorResponse) => {
        this.confirming = false;
        if (failure.status === 400) {
          this.confirmationUncertain = false;
          this.pendingConfirmationDraftId = '';
          this.pendingConfirmationMask = undefined;
          this.message =
            '空または不正なマスクは確定できません。マスクを確認して再試行してください。';
        } else {
          this.confirmationUncertain = true;
          this.message =
            '確定結果を確認できません。編集内容を保持し、同じ下書きとマスクで再確認してください。';
        }
        this.notifyChange();
      },
    });
  }

  retrySaveMask(): void {
    if (
      !this.draftId ||
      !this.maskStateReady ||
      !this.dirty ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain
    )
      return;
    this.persistMask();
  }

  private createDraft(prepared: PreparedDraftImage): void {
    this.api.createDraft(prepared).subscribe({
      next: (created) => {
        this.draftSelectionGeneration++;
        this.animatedImageNotice = prepared.animated;
        localStorage.setItem(CURRENT_DRAFT_KEY, created.draftId);
        this.importing = false;
        this.openDraft(created.draftId);
        this.notifyChange();
      },
      error: () => {
        this.importing = false;
        this.message = '画像を下書きへ保存できませんでした。入力画像は変更していません。';
        this.notifyChange();
      },
    });
  }

  private restoreLastDraft(): void {
    const selectionGeneration = this.draftSelectionGeneration;
    const fallbackDraftId = localStorage.getItem(CURRENT_DRAFT_KEY);
    this.api.getCurrentDraft().subscribe({
      next: (response) => {
        if (selectionGeneration !== this.draftSelectionGeneration) return;
        const draftId = response.body?.draftId;
        if (draftId) {
          localStorage.setItem(CURRENT_DRAFT_KEY, draftId);
          this.openDraft(draftId);
        } else if (fallbackDraftId) {
          // 旧版から残る同一OriginのIDは移行用の補助としてだけ試す。確定済みなら画像GETの404で除く。
          this.openDraft(fallbackDraftId);
        } else {
          localStorage.removeItem(CURRENT_DRAFT_KEY);
          this.notifyChange();
        }
      },
      error: () => {
        if (selectionGeneration !== this.draftSelectionGeneration) return;
        // サーバー照会が一時失敗した場合だけ、同じOriginに残る補助記録を使う。
        if (fallbackDraftId) this.openDraft(fallbackDraftId);
        else {
          this.message =
            '最後に開いた下書きを確認できません。画像を選ぶか、アプリを再読み込みしてください。';
          this.notifyChange();
        }
      },
    });
  }

  private openDraft(draftId: string): void {
    const generation = ++this.draftLoadGeneration;
    this.resetCandidateState();
    this.retryableDraftId = '';
    this.loading = true;
    this.maskStateReady = false;
    this.draftId = draftId;
    this.annotation = '';
    this.annotationReady = false;
    this.annotationLoading = true;
    this.annotationSaving = false;
    this.annotationDirty = false;
    this.annotationMessage = '説明を読み込んでいます。';
    this.message = '下書き画像を読み込んでいます。';
    this.api.getInputImage(draftId).subscribe({
      next: (response) => {
        if (generation !== this.draftLoadGeneration) return;
        if (!response.body) {
          this.failDraftLoad('下書き画像を読み込めませんでした。もう一度試せます。', draftId, true);
          return;
        }
        this.width = Number(response.headers.get('X-Image-Width'));
        this.height = Number(response.headers.get('X-Image-Height'));
        if (!this.width || !this.height || this.width * this.height > MAX_IMAGE_PIXELS) {
          this.failDraftLoad('下書き画像の寸法が不正です。もう一度取得できます。', draftId, true);
          return;
        }
        this.inputImageBlob = response.body;
        if (this.objectUrl) URL.revokeObjectURL(this.objectUrl);
        this.objectUrl = URL.createObjectURL(response.body);
        this.imageUrl = this.objectUrl;
        this.pixels = new Uint8Array(this.width * this.height);
        this.candidatePixels = new Uint8Array();
        this.undoHistory = [];
        this.redoHistory = [];
        this.dirty = false;
        this.loading = false;
        this.loadAnnotation(draftId, generation);
        this.restoreMaskState(draftId, generation);
        this.notifyChange();
      },
      error: (failure: HttpErrorResponse) => {
        if (generation !== this.draftLoadGeneration) return;
        if (failure.status === 404) {
          if (localStorage.getItem(CURRENT_DRAFT_KEY) === draftId)
            localStorage.removeItem(CURRENT_DRAFT_KEY);
          this.failDraftLoad('下書きは既に確定または削除されています。画像を選び直してください。');
        } else {
          this.failDraftLoad(
            '下書き画像を取得できませんでした。下書きIDを保持して再試行できます。',
            draftId,
            true,
          );
        }
      },
    });
  }

  retryDraftLoad(): void {
    if (!this.retryableDraftId || this.loading) return;
    this.openDraft(this.retryableDraftId);
  }

  private loadAnnotation(draftId: string, generation: number): void {
    this.annotationLoading = true;
    this.annotationReady = false;
    this.api.getAnnotation(draftId).subscribe({
      next: (response) => {
        if (generation !== this.draftLoadGeneration || this.draftId !== draftId) return;
        this.annotation = response.annotation ?? '';
        this.annotationReady = true;
        this.annotationLoading = false;
        this.annotationDirty = false;
        this.annotationMessage = '';
        this.notifyChange();
      },
      error: () => {
        if (generation !== this.draftLoadGeneration || this.draftId !== draftId) return;
        this.annotationLoading = false;
        this.annotationReady = false;
        this.annotationMessage = '説明を読み込めません。確定前に読み込みを再試行してください。';
        this.notifyChange();
      },
    });
  }

  private persistAnnotation(): void {
    if (!this.draftId || !this.annotationReady || this.annotationSaving || !this.annotationDirty)
      return;
    const draftId = this.draftId;
    const generation = this.draftLoadGeneration;
    const saving = this.annotation;
    this.annotationSaving = true;
    this.api.saveAnnotation(draftId, saving).subscribe({
      next: (response) => {
        if (generation !== this.draftLoadGeneration || this.draftId !== draftId) return;
        this.annotationSaving = false;
        if (this.annotation === saving) {
          this.annotation = response.annotation ?? '';
          this.annotationDirty = false;
          this.annotationMessage = '';
        } else {
          this.annotationDirty = true;
          this.persistAnnotation();
        }
        this.notifyChange();
      },
      error: () => {
        if (generation !== this.draftLoadGeneration || this.draftId !== draftId) return;
        this.annotationSaving = false;
        this.annotationDirty = true;
        this.annotationMessage = '説明を下書きへ保存できませんでした。再試行してください。';
        this.notifyChange();
      },
    });
  }

  private restoreMaskState(draftId: string, generation: number): void {
    const inputImageBlob = this.inputImageBlob;
    const width = this.width;
    const height = this.height;
    this.api.restoreMask(draftId).subscribe({
      next: async (response) => {
        if (generation !== this.draftLoadGeneration) return;
        if (response.status === 204) {
          const initialMask = await this.initialMaskFromInputImage(inputImageBlob, width, height);
          if (generation !== this.draftLoadGeneration) return;
          this.setPixels(initialMask);
          this.maskStateReady = true;
          this.message = initialMask.some((sample) => sample > 0)
            ? '透明度から初期マスクを作りました。内容を確認して修正してください。'
            : '下書きを開きました。候補を求めるか、マスクを指定してください。';
          this.renderOverlays();
          this.notifyChange();
          return;
        }
        if (!response.body) {
          const initialMask = await this.initialMaskFromInputImage(inputImageBlob, width, height);
          if (generation !== this.draftLoadGeneration) return;
          this.setPixels(initialMask);
          this.maskStateReady = true;
          this.message = '保存済みマスクを取得できませんでした。新しい編集を始めてください。';
          this.notifyChange();
          return;
        }
        try {
          const bytes = new Uint8Array(await response.body.arrayBuffer());
          if (generation !== this.draftLoadGeneration) return;
          const restored = this.decodeMask(bytes);
          this.setPixels(restored);
          this.maskStateReady = true;
          const maskState = response.headers.get('X-Draft-Mask-State');
          const lostEdits = response.headers.get('X-Unsaved-Edits-May-Have-Been-Lost');
          this.message = this.restoredMaskMessage(maskState, lostEdits);
          this.notifyChange();
        } catch {
          if (generation !== this.draftLoadGeneration) return;
          const initialMask = await this.initialMaskFromInputImage(inputImageBlob, width, height);
          if (generation !== this.draftLoadGeneration) return;
          this.setPixels(initialMask);
          this.maskStateReady = true;
          this.message =
            '保存済みマスクを復元できません。記録を変更せず、新しい編集を始められます。';
          this.notifyChange();
        }
      },
      error: async (failure: HttpErrorResponse) => {
        if (generation !== this.draftLoadGeneration) return;
        if (
          failure.status === 409 &&
          failure.headers.get('X-Draft-Mask-State') === 'unrestorable'
        ) {
          const initialMask = await this.initialMaskFromInputImage(inputImageBlob, width, height);
          if (generation !== this.draftLoadGeneration) return;
          this.setPixels(initialMask);
          this.maskStateReady = true;
          this.message =
            '保存済みマスクを復元できません。記録を変更せず、新しい編集を始められます。';
          this.notifyChange();
        } else {
          this.message = 'マスクの保存状態を確認できません。安全のため編集を開始していません。';
          this.notifyChange();
        }
      },
    });
  }

  private requestCandidate(): void {
    if (!this.draftId || this.candidatePending) return;
    if (this.includePoints.length === 0) {
      this.candidateMessage = '候補推定には含める点を1つ以上置いてください。';
      return;
    }
    this.candidatePending = true;
    const generation = ++this.candidateGeneration;
    const draftId = this.draftId;
    const includePoints = this.includePoints.map((point) => ({ ...point }));
    const excludePoints = this.excludePoints.map((point) => ({ ...point }));
    this.candidateAvailable = false;
    this.overlayView = 'edited';
    this.candidateMessage = '候補の推定を受け付けています。';
    this.api.submitCandidate(draftId, includePoints, excludePoints).subscribe({
      next: (response) => {
        if (!this.isCurrentCandidateRequest(draftId, generation)) return;
        this.candidateExecutionId = response.executionId;
        this.handleCandidateResponse(draftId, response, 0, generation);
      },
      error: (failure: HttpErrorResponse) => {
        if (!this.isCurrentCandidateRequest(draftId, generation)) return;
        const acceptedSnapshot = this.candidateResponseFrom(failure.error);
        if (failure.status === 409 && acceptedSnapshot) {
          // 409でも実行スナップショットが含まれる場合は受付済みの照会応答として扱う。
          this.candidateExecutionId = acceptedSnapshot.executionId;
          this.candidatePending = true;
          this.candidateMessage = '候補処理の状態を照会しています。';
          this.inquireCandidate(draftId, acceptedSnapshot.executionId, 0, generation);
          this.notifyChange();
          return;
        }
        this.candidatePending = false;
        this.candidateMessage =
          failure.status === 409
            ? 'ワーカーが処理中です。候補は上書きせず、同じ操作で再度依頼してください。'
            : '候補を依頼できませんでした。現在のブラシ編集は保持されています。';
        this.notifyChange();
      },
    });
  }

  private inquireCandidate(
    draftId: string,
    executionId: string,
    count: number,
    generation: number,
  ): void {
    if (!this.isCurrentCandidateRequest(draftId, generation)) return;
    this.api.inquireCandidate(draftId, executionId).subscribe({
      next: (response) => {
        if (!this.isCurrentCandidateRequest(draftId, generation)) return;
        this.handleCandidateResponse(draftId, response, count, generation);
      },
      error: () => {
        if (!this.isCurrentCandidateRequest(draftId, generation)) return;
        this.candidatePending = false;
        this.candidateMessage = '候補の状態を確認できません。同じ実行IDで再照会できます。';
        this.notifyChange();
      },
    });
  }

  private handleCandidateResponse(
    draftId: string,
    response: MaskCandidateResponse,
    count: number,
    generation: number,
  ): void {
    if (!this.isCurrentCandidateRequest(draftId, generation)) return;
    this.candidateExecutionId = response.executionId;
    if (response.state === 'succeeded' && response.candidateImageUrl) {
      this.api.getCandidateImage(draftId, response.executionId).subscribe({
        next: async (blob) => {
          if (!this.isCurrentCandidateRequest(draftId, generation)) return;
          try {
            const decoded = decodePng(new Uint8Array(await blob.arrayBuffer()));
            if (!this.isCurrentCandidateRequest(draftId, generation)) return;
            if (
              decoded.channels !== 1 ||
              decoded.width !== this.width ||
              decoded.height !== this.height
            ) {
              throw new Error('候補PNGの形式または寸法が一致しない');
            }
            this.candidatePixels = Uint8Array.from(decoded.data, (sample) =>
              sample > 0 ? 255 : 0,
            );
            this.candidateAvailable = true;
            this.candidatePending = false;
            this.candidateMessage =
              '候補を別表示に読み込みました。内容を確認して採用してください。';
            this.renderOverlays();
            this.notifyChange();
          } catch {
            if (!this.isCurrentCandidateRequest(draftId, generation)) return;
            this.candidatePending = false;
            this.candidateMessage =
              '候補画像を読み取れませんでした。現在の編集は保持されています。';
            this.notifyChange();
          }
        },
        error: () => {
          if (!this.isCurrentCandidateRequest(draftId, generation)) return;
          this.candidatePending = false;
          this.candidateMessage = '候補画像を取得できませんでした。現在の編集は保持されています。';
          this.notifyChange();
        },
      });
      return;
    }
    if (response.state === 'failed') {
      this.candidatePending = false;
      this.candidateMessage = `候補を作れませんでした${response.failureReason ? `: ${response.failureReason}` : '。ブラシで編集できます。'}`;
      this.notifyChange();
      return;
    }
    if (count >= MAX_CANDIDATE_POLLS) {
      this.candidatePending = false;
      this.candidateMessage = '候補の状態を確認できません。再送せず、同じ実行IDで再照会できます。';
      this.notifyChange();
      return;
    }
    this.candidateMessage =
      response.state === 'unknown'
        ? '候補状態を確認できません。同じ実行IDで再照会しています。'
        : '候補を推定しています。';
    this.notifyChange();
    this.candidateTimer = setTimeout(
      () => this.inquireCandidate(draftId, response.executionId, count + 1, generation),
      CANDIDATE_POLL_INTERVAL_MS,
    );
  }

  private candidateResponseFrom(value: unknown): MaskCandidateResponse | undefined {
    if (typeof value !== 'object' || value === null) return undefined;
    const response = value as Partial<MaskCandidateResponse>;
    if (
      typeof response.executionId !== 'string' ||
      !['running', 'succeeded', 'failed', 'unknown'].includes(response.state ?? '')
    )
      return undefined;
    return response as MaskCandidateResponse;
  }

  private isCurrentCandidateRequest(draftId: string, generation: number): boolean {
    return this.draftId === draftId && this.candidateGeneration === generation;
  }

  private resetCandidateState(): void {
    this.candidateGeneration++;
    if (this.candidateTimer) clearTimeout(this.candidateTimer);
    this.candidateTimer = undefined;
    this.includePoints = [];
    this.excludePoints = [];
    this.candidatePixels = new Uint8Array();
    this.candidateExecutionId = '';
    this.candidatePending = false;
    this.candidateAvailable = false;
    this.candidateMessage = '';
    this.overlayView = 'edited';
    this.notifyChange();
  }

  private persistMask(): void {
    if (!this.draftId || !this.maskStateReady || this.saving) return;
    const draftId = this.draftId;
    this.saving = true;
    this.dirty = true;
    this.message = 'マスクの編集状態を保存しています。';
    this.api.saveMask(draftId, this.encodeMaskBlob(this.pixels)).subscribe({
      next: () => {
        this.saving = false;
        this.dirty = false;
        this.message = 'マスクの編集状態を保存しました。';
        this.notifyChange();
      },
      error: () => {
        this.saving = false;
        this.dirty = true;
        this.message = 'マスクの保存に失敗しました。確定前に保存状態を確認してください。';
        this.notifyChange();
      },
    });
  }

  private replaceMask(next: Uint8Array): void {
    if (
      !this.draftId ||
      !this.maskStateReady ||
      this.importing ||
      this.saving ||
      this.confirming ||
      this.confirmationUncertain ||
      this.samePixels(this.pixels, next)
    )
      return;
    this.rememberUndo(this.pixels);
    this.redoHistory = [];
    this.setPixels(next);
    this.persistMask();
  }

  private setPixels(next: Uint8Array): void {
    this.pixels = next;
    this.renderOverlays();
  }

  private async initialMaskFromInputImage(
    inputImageBlob = this.inputImageBlob,
    width = this.width,
    height = this.height,
  ): Promise<Uint8Array> {
    const empty = new Uint8Array(width * height);
    if (!inputImageBlob) return empty;
    try {
      const decoded = decodePng(new Uint8Array(await inputImageBlob.arrayBuffer()));
      if (decoded.width !== width || decoded.height !== height) return empty;
      const alphaChannel = decoded.channels === 4 ? 3 : decoded.channels === 2 ? 1 : -1;
      if (alphaChannel < 0) return empty;
      let containsTransparency = false;
      for (let index = alphaChannel; index < decoded.data.length; index += decoded.channels) {
        if (decoded.data[index] < 255) {
          containsTransparency = true;
          break;
        }
      }
      if (!containsTransparency) return empty;
      const initial = new Uint8Array(width * height);
      for (let pixel = 0; pixel < initial.length; pixel++) {
        initial[pixel] = decoded.data[pixel * decoded.channels + alphaChannel] > 0 ? 255 : 0;
      }
      return initial;
    } catch {
      return empty;
    }
  }

  private renderOverlays(): void {
    this.renderOverlay(
      this.editedCanvas?.nativeElement,
      this.overlayView === 'edited' ? this.pixels : new Uint8Array(),
      [246, 82, 78],
    );
    this.renderOverlay(
      this.candidateCanvas?.nativeElement,
      this.overlayView === 'candidate' ? this.candidatePixels : new Uint8Array(),
      [66, 205, 180],
    );
  }

  private renderOverlay(
    canvas: HTMLCanvasElement | undefined,
    samples: Uint8Array,
    color: [number, number, number],
  ): void {
    if (!canvas || !this.width || !this.height) return;
    if (canvas.width !== this.width || canvas.height !== this.height) {
      canvas.width = this.width;
      canvas.height = this.height;
    }
    const context = canvas.getContext('2d');
    if (!context) return;
    const image = context.createImageData(this.width, this.height);
    for (let index = 0; index < this.width * this.height; index++) {
      const coverage = samples[index] ?? 0;
      const offset = index * 4;
      image.data[offset] = color[0];
      image.data[offset + 1] = color[1];
      image.data[offset + 2] = color[2];
      image.data[offset + 3] = Math.round((coverage / 255) * this.overlayOpacity * 220);
    }
    context.putImageData(image, 0, 0);
  }

  private imagePoint(event: PointerEvent): MaskPoint | undefined {
    const canvas = event.currentTarget as HTMLCanvasElement;
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return undefined;
    const x = Math.floor(((event.clientX - rect.left) / rect.width) * this.width);
    const y = Math.floor(((event.clientY - rect.top) / rect.height) * this.height);
    if (x < 0 || y < 0 || x >= this.width || y >= this.height) return undefined;
    return { x, y };
  }

  private paintSegment(from: MaskPoint, to: MaskPoint, value: number): void {
    const distance = Math.hypot(to.x - from.x, to.y - from.y);
    const step = Math.max(1, this.brushSize / 3);
    const count = Math.max(1, Math.ceil(distance / step));
    for (let index = 0; index <= count; index++) {
      const ratio = index / count;
      this.stamp(
        {
          x: Math.round(from.x + (to.x - from.x) * ratio),
          y: Math.round(from.y + (to.y - from.y) * ratio),
        },
        value,
      );
    }
  }

  private stamp(center: MaskPoint, value: number): void {
    const radius = Math.max(1, this.brushSize / 2);
    const radiusSquared = radius * radius;
    const minX = Math.max(0, Math.floor(center.x - radius));
    const maxX = Math.min(this.width - 1, Math.ceil(center.x + radius));
    const minY = Math.max(0, Math.floor(center.y - radius));
    const maxY = Math.min(this.height - 1, Math.ceil(center.y + radius));
    for (let y = minY; y <= maxY; y++) {
      for (let x = minX; x <= maxX; x++) {
        const dx = x - center.x;
        const dy = y - center.y;
        if (dx * dx + dy * dy <= radiusSquared) this.pixels[y * this.width + x] = value;
      }
    }
  }

  private encodeMask(pixels: Uint8Array): Uint8Array {
    return encodePng({
      width: this.width,
      height: this.height,
      data: pixels,
      channels: 1,
      depth: 8,
    });
  }

  private encodeMaskBlob(pixels: Uint8Array): Blob {
    const encoded = this.encodeMask(pixels);
    const buffer = encoded.buffer.slice(
      encoded.byteOffset,
      encoded.byteOffset + encoded.byteLength,
    ) as ArrayBuffer;
    return new Blob([buffer], { type: 'image/png' });
  }

  private decodeMask(bytes: Uint8Array): Uint8Array {
    const decoded = decodePng(bytes);
    if (decoded.channels !== 1 || decoded.width !== this.width || decoded.height !== this.height) {
      throw new Error('保存済みマスクの形式または寸法が一致しない');
    }
    return Uint8Array.from(decoded.data, (sample) => (sample > 0 ? 255 : 0));
  }

  private rememberUndo(pixels: Uint8Array): void {
    this.undoHistory.push(this.encodeMask(pixels));
    if (this.undoHistory.length > MAX_HISTORY_ENTRIES) this.undoHistory.shift();
  }

  private hasNonEmptyMask(): boolean {
    return this.pixels.some((sample) => sample > 0);
  }

  private samePixels(left: Uint8Array, right: Uint8Array): boolean {
    if (left.length !== right.length) return false;
    for (let index = 0; index < left.length; index++)
      if (left[index] !== right[index]) return false;
    return true;
  }

  private failDraftLoad(message: string, draftId?: string, retryable = false): void {
    this.loading = false;
    this.draftId = '';
    this.imageUrl = '';
    this.width = 0;
    this.height = 0;
    this.retryableDraftId = retryable ? (draftId ?? '') : '';
    this.message = message;
    this.notifyChange();
  }

  private notifyChange(): void {
    this.changeDetector.markForCheck();
  }

  private imageImportFailureMessage(failure: unknown): string {
    if (failure instanceof ImageImportError) {
      switch (failure.reason) {
        case 'unsupported_format':
          return 'PNG、JPEG、WebPの画像を選択してください。';
        case 'too_large':
          return `画像は20 MiB以下、展開後は${MAX_IMAGE_PIXELS.toLocaleString()}画素以下にしてください。`;
        case 'decoder_unavailable':
          return 'このブラウザーでは画像を読み込めません。対応ブラウザーで開き直してください。';
        case 'invalid_image':
          return '画像を読み取れません。壊れていないPNG、JPEG、WebPを選択してください。';
      }
    }
    return '画像を読み取れません。PNG、JPEG、WebPを選択してください。';
  }
}
