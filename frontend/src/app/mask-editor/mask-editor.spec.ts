import { HttpErrorResponse, HttpHeaders, HttpResponse } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { decode, encode } from 'fast-png';
import { of, Subject, throwError } from 'rxjs';
import { ImageImportService, PreparedDraftImage } from './image-import';
import { MaskCandidateResponse, MaskEditorApi } from './mask-editor-api';
import { MaskEditor } from './mask-editor';

describe('MaskEditor', () => {
  type ApiMethod =
    | 'createDraft'
    | 'createDraftFromJob'
    | 'getCurrentDraft'
    | 'getInputImage'
    | 'getAnnotation'
    | 'saveAnnotation'
    | 'restoreMask'
    | 'saveMask'
    | 'submitCandidate'
    | 'inquireCandidate'
    | 'getCandidateImage'
    | 'confirm';
  type ApiMock = { [Method in ApiMethod]: ReturnType<typeof vi.fn> };
  let api: ApiMock;
  let imageImport: { prepare: ReturnType<typeof vi.fn> };
  let fixture: ComponentFixture<MaskEditor>;
  let context: {
    createImageData: ReturnType<typeof vi.fn>;
    putImageData: ReturnType<typeof vi.fn>;
  };
  let oldCanvasContext: PropertyDescriptor | undefined;
  let oldCreateObjectUrl: PropertyDescriptor | undefined;
  let oldRevokeObjectUrl: PropertyDescriptor | undefined;

  beforeEach(() => {
    localStorage.clear();
    context = {
      createImageData: vi.fn(() => ({ data: new Uint8ClampedArray(2 * 2 * 4) })),
      putImageData: vi.fn(),
    };
    oldCanvasContext = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, 'getContext');
    Object.defineProperty(HTMLCanvasElement.prototype, 'getContext', {
      configurable: true,
      value: vi.fn(() => context),
    });
    oldCreateObjectUrl = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
    oldRevokeObjectUrl = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: vi.fn(() => 'blob:oriented'),
    });
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() });

    api = {
      getCurrentDraft: vi.fn().mockReturnValue(of(new HttpResponse({ body: null }))),
      createDraftFromJob: vi.fn().mockReturnValue(
        of({
          draftId: 'draft-copy',
          width: 2,
          height: 2,
          inputImageUrl: '/api/drafts/draft-copy/input-image',
        }),
      ),
      createDraft: vi.fn().mockReturnValue(
        of({
          draftId: 'draft-1',
          width: 2,
          height: 2,
          inputImageUrl: '/api/drafts/draft-1/input-image',
        }),
      ),
      getInputImage: vi.fn().mockReturnValue(
        of(
          new HttpResponse({
            body: new Blob(['oriented'], { type: 'image/png' }),
            headers: new HttpHeaders({ 'X-Image-Width': '2', 'X-Image-Height': '2' }),
          }),
        ),
      ),
      getAnnotation: vi.fn().mockReturnValue(of({ annotation: null })),
      saveAnnotation: vi
        .fn()
        .mockImplementation((_draftId: string, annotation: string) =>
          of({ annotation: annotation.trim() ? annotation : null }),
        ),
      restoreMask: vi.fn().mockReturnValue(of(new HttpResponse<Blob>({ status: 204 }))),
      saveMask: vi.fn().mockReturnValue(of(undefined)),
      submitCandidate: vi.fn().mockReturnValue(
        of({
          executionId: 'exec-1',
          state: 'succeeded',
          failureReason: null,
          candidateImageUrl: '/candidate.png',
        }),
      ),
      inquireCandidate: vi.fn(),
      getCandidateImage: vi.fn().mockReturnValue(of(grayPng(2, 2, [255, 0, 0, 255]))),
      confirm: vi.fn().mockReturnValue(of({ jobId: 'job-1', cleanupPending: false })),
    };
    imageImport = { prepare: vi.fn().mockResolvedValue(preparedImage()) };
    TestBed.configureTestingModule({
      imports: [MaskEditor],
      providers: [
        { provide: MaskEditorApi, useValue: api },
        { provide: ImageImportService, useValue: imageImport },
      ],
    });
    fixture = TestBed.createComponent(MaskEditor);
    fixture.detectChanges();
  });

  afterEach(() => {
    fixture.destroy();
    restoreDescriptor(HTMLCanvasElement.prototype, 'getContext', oldCanvasContext);
    restoreDescriptor(URL, 'createObjectURL', oldCreateObjectUrl);
    restoreDescriptor(URL, 'revokeObjectURL', oldRevokeObjectUrl);
    localStorage.clear();
  });

  it('確定済みジョブから複製したマスクを編集用コピーとして開く', async () => {
    api.restoreMask.mockReturnValue(
      of(
        new HttpResponse<Blob>({
          status: 200,
          body: grayPng(2, 2, [255, 0, 0, 0]),
          headers: new HttpHeaders({ 'X-Draft-Mask-State': 'confirmed_copy' }),
        }),
      ),
    );

    fixture.componentInstance.startDraftFromJob('job-source');
    fixture.detectChanges();
    await waitForRestore(fixture);
    fixture.detectChanges();

    expect(api.createDraftFromJob).toHaveBeenCalledWith('job-source');
    expect(fixture.componentInstance.draftId).toBe('draft-copy');
    expect(fixture.componentInstance.message).toContain('確定済みマスクの編集用コピー');
    expect(fixture.componentInstance.maskStateReady).toBe(true);
  });

  it('候補を別に取得・表示し、採用だけで編集内容を置き換えてグレースケールPNGとして保存する', async () => {
    await importImage(fixture);
    const canvas = editedCanvas(fixture);
    fixture.componentInstance.startPointer(pointerEvent(canvas, 0.5, 0.5));
    expect(api.submitCandidate).toHaveBeenCalledWith('draft-1', [{ x: 0, y: 0 }], []);
    await settle();

    expect(fixture.componentInstance.candidateAvailable).toBe(true);
    expect(fixture.componentInstance.canConfirm).toBe(false);
    const edited = fixture.componentInstance as unknown as { pixels: Uint8Array };
    expect(edited.pixels).toEqual(new Uint8Array(4));

    fixture.componentInstance.adoptCandidate();
    expect(api.saveMask).toHaveBeenCalledOnce();
    const saved = api.saveMask.mock.calls[0][1] as Blob;
    const decoded = decode(new Uint8Array(await saved.arrayBuffer()));
    expect(saved.type).toBe('image/png');
    expect(decoded.channels).toBe(1);
    expect(decoded.width).toBe(2);
    expect(decoded.height).toBe(2);
    expect(Array.from(decoded.data)).toEqual([255, 0, 0, 255]);
    expect(fixture.componentInstance.canConfirm).toBe(true);
    expect(fixture.componentInstance.overlayView).toBe('edited');
    const adoptedEditedOverlay = context.putImageData.mock.calls.at(-2)?.[0] as ImageData;
    expect(adoptedEditedOverlay.data.some((value, index) => index % 4 === 3 && value > 0)).toBe(
      true,
    );
  });

  it('画像の説明を下書きへ保存し、500文字制限を超える値を送らない', async () => {
    api.getAnnotation.mockReturnValue(of({ annotation: '前の説明' }));
    await importImage(fixture);
    const component = fixture.componentInstance;

    expect(component.annotation).toBe('前の説明');
    component.updateAnnotation('右側から見た画像です。\n裏面を確認してください。');
    expect(api.saveAnnotation).toHaveBeenCalledWith(
      'draft-1',
      '右側から見た画像です。\n裏面を確認してください。',
    );
    expect(component.annotationDirty).toBe(false);

    const callsBeforeLimit = api.saveAnnotation.mock.calls.length;
    component.updateAnnotation('😀'.repeat(501));
    expect(api.saveAnnotation).toHaveBeenCalledTimes(callsBeforeLimit);
    expect(component.annotationMessage).toContain('500文字以内');
    expect(component.annotation).toBe('右側から見た画像です。\n裏面を確認してください。');

    component.updateAnnotation('😀'.repeat(500));
    expect(api.saveAnnotation).toHaveBeenLastCalledWith('draft-1', '😀'.repeat(500));
  });

  it('透明画素がある画像ではalpha>0を初期マスクにし、完全不透明画像は空から始める', async () => {
    api.getInputImage.mockReturnValue(
      of(
        new HttpResponse({
          body: rgbaPng(2, 2, [10, 20, 30, 0, 10, 20, 30, 1, 10, 20, 30, 128, 10, 20, 30, 255]),
          headers: new HttpHeaders({ 'X-Image-Width': '2', 'X-Image-Height': '2' }),
        }),
      ),
    );
    await importImage(fixture);
    const pixels = (fixture.componentInstance as unknown as { pixels: Uint8Array }).pixels;
    expect(Array.from(pixels)).toEqual([0, 255, 255, 255]);
    expect(fixture.componentInstance.message).toContain('透明度から初期マスク');

    api.getInputImage.mockReturnValue(
      of(
        new HttpResponse({
          body: rgbaPng(2, 2, new Array(4).fill([10, 20, 30, 255]).flat()),
          headers: new HttpHeaders({ 'X-Image-Width': '2', 'X-Image-Height': '2' }),
        }),
      ),
    );
    await fixture.componentInstance.onFileSelected({
      target: { files: [preparedImage().originalFile], value: 'selected.png' },
    } as unknown as Event);
    await waitForRestore(fixture);
    fixture.detectChanges();
    const opaquePixels = (fixture.componentInstance as unknown as { pixels: Uint8Array }).pixels;
    expect(Array.from(opaquePixels)).toEqual([0, 0, 0, 0]);
  });

  it('除く点だけでは候補を送らず、含める点を加えた後に両方の点を送る', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    const canvas = editedCanvas(fixture);
    component.selectTool('candidate-exclude');
    component.startPointer(pointerEvent(canvas, 1.5, 1.5));
    expect(api.submitCandidate).not.toHaveBeenCalled();
    expect(component.candidateMessage).toContain('含める点を1つ以上');

    component.selectTool('candidate-include');
    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    expect(api.submitCandidate).toHaveBeenCalledWith('draft-1', [{ x: 0, y: 0 }], [{ x: 1, y: 1 }]);
  });

  it('拡大・重ね表示・ブラシ径を調整し、拡大後も元画像座標へ候補点を置く', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    component.setZoom('2');
    component.setOpacity('75');
    component.setBrushSize('48');

    expect(component.zoom).toBe(2);
    expect(component.stageWidth).toBe(4);
    expect(component.stageHeight).toBe(4);
    expect(component.overlayOpacity).toBe(0.75);
    expect(component.brushSize).toBe(48);

    const scaledCanvas = {
      getBoundingClientRect: () => new DOMRect(0, 0, 4, 4),
    } as HTMLCanvasElement;
    component.startPointer(pointerEvent(scaledCanvas, 3.1, 1.9));
    expect(api.submitCandidate).toHaveBeenCalledWith('draft-1', [{ x: 1, y: 0 }], []);
  });

  it('空マスクを確定せず、ブラシの追加・削除は個別保存後にだけ確定する', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    const jobConfirmed = vi.fn();
    component.jobConfirmed.subscribe(jobConfirmed);
    component.confirmMask();
    expect(api.confirm).not.toHaveBeenCalled();
    expect(component.message).toContain('マスクが空');

    component.selectTool('brush-add');
    const canvas = editedCanvas(fixture);
    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    component.finishPointer(pointerEvent(canvas, 0.5, 0.5));
    expect(api.saveMask).toHaveBeenCalledTimes(1);
    expect(component.canConfirm).toBe(true);

    component.selectTool('brush-remove');
    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    component.finishPointer(pointerEvent(canvas, 0.5, 0.5));
    expect(api.saveMask).toHaveBeenCalledTimes(2);
    expect(component.canConfirm).toBe(false);
    component.confirmMask();
    expect(api.confirm).not.toHaveBeenCalled();

    component.selectTool('brush-add');
    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    component.finishPointer(pointerEvent(canvas, 0.5, 0.5));
    component.confirmMask();
    expect(api.confirm).toHaveBeenCalledOnce();
    expect(component.message).toContain('job-1');
    expect(jobConfirmed).toHaveBeenCalledWith('job-1');
  });

  it('描画ストローク中はUndo・Redoを受け付けず、確定後の履歴を保つ', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    const canvas = editedCanvas(fixture);
    component.selectTool('brush-add');
    component.setBrushSize('1');

    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    component.finishPointer(pointerEvent(canvas, 0.5, 0.5));
    expect(component.undoAvailable).toBe(true);
    const beforeSecondStroke = (component as unknown as { pixels: Uint8Array }).pixels.slice();

    component.startPointer(pointerEvent(canvas, 1.5, 1.5));
    const duringStroke = (component as unknown as { pixels: Uint8Array }).pixels.slice();
    expect(component.undoAvailable).toBe(false);
    expect(component.redoAvailable).toBe(false);

    component.undo();
    component.redo();
    expect((component as unknown as { pixels: Uint8Array }).pixels).toEqual(duringStroke);

    component.finishPointer(pointerEvent(canvas, 1.5, 1.5));
    expect(component.undoAvailable).toBe(true);
    component.undo();
    expect((component as unknown as { pixels: Uint8Array }).pixels).toEqual(beforeSecondStroke);
    expect(component.redoAvailable).toBe(true);
    component.redo();
    expect((component as unknown as { pixels: Uint8Array }).pixels).toEqual(duringStroke);
  });

  it('マスク確定中はUndo・Redoと候補採用を止める', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    const confirmResponse = new Subject<{ jobId: string; cleanupPending: boolean }>();
    api.confirm.mockReturnValueOnce(confirmResponse);
    component.selectAll();
    component.selectTool('candidate-include');
    component.startPointer(pointerEvent(editedCanvas(fixture), 0.5, 0.5));
    await settle();
    expect(component.candidateAvailable).toBe(true);

    component.confirmMask();
    expect(component.confirming).toBe(true);
    expect(component.undoAvailable).toBe(false);
    expect(component.redoAvailable).toBe(false);
    component.undo();
    component.redo();
    component.adoptCandidate();

    const pixels = (component as unknown as { pixels: Uint8Array }).pixels;
    expect(Array.from(pixels)).toEqual([255, 255, 255, 255]);
    expect(component.candidateAvailable).toBe(true);
    expect(component.confirming).toBe(true);
    confirmResponse.error(new HttpErrorResponse({ status: 500 }));
  });

  it('復元不能が明示されたときは知らせて新規編集を許す', async () => {
    api.restoreMask.mockReturnValue(
      throwError(
        () =>
          new HttpErrorResponse({
            status: 409,
            headers: new HttpHeaders({ 'X-Draft-Mask-State': 'unrestorable' }),
          }),
      ),
    );
    await importImage(fixture);
    expect(fixture.componentInstance.message).toContain('復元できません');
    expect(fixture.componentInstance.maskStateReady).toBe(true);
    fixture.componentInstance.selectAll();
    expect(api.saveMask).toHaveBeenCalledOnce();
  });

  it('復元照会の通信失敗では空マスクで編集・確定できない', async () => {
    api.restoreMask.mockReturnValue(throwError(() => new HttpErrorResponse({ status: 503 })));
    await importImage(fixture);
    expect(fixture.componentInstance.message).toContain('安全のため');
    expect(fixture.componentInstance.maskStateReady).toBe(false);
    fixture.componentInstance.selectAll();
    fixture.componentInstance.confirmMask();
    expect(api.saveMask).not.toHaveBeenCalled();
    expect(api.confirm).not.toHaveBeenCalled();
  });

  it('マスク保存失敗後に編集を再保存してから確定できる', async () => {
    api.saveMask.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 500 })));
    await importImage(fixture);
    const component = fixture.componentInstance;
    component.selectTool('brush-add');
    const canvas = editedCanvas(fixture);
    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    component.finishPointer(pointerEvent(canvas, 0.5, 0.5));

    expect(component.dirty).toBe(true);
    expect(component.canConfirm).toBe(false);
    component.retrySaveMask();
    expect(component.dirty).toBe(false);
    expect(component.canConfirm).toBe(true);
    component.confirmMask();
    expect(api.confirm).toHaveBeenCalledOnce();
  });

  it('下書き切替時に候補点を破棄し、前の受付応答を新しい下書きへ適用しない', async () => {
    await importImage(fixture);
    const oldCandidate = new Subject<MaskCandidateResponse>();
    api.submitCandidate.mockReturnValueOnce(oldCandidate);
    const component = fixture.componentInstance;
    component.selectTool('candidate-include');
    component.startPointer(pointerEvent(editedCanvas(fixture), 0.5, 0.5));
    expect(api.submitCandidate).toHaveBeenCalledWith('draft-1', [{ x: 0, y: 0 }], []);

    api.createDraft.mockReturnValueOnce(
      of({
        draftId: 'draft-2',
        width: 2,
        height: 2,
        inputImageUrl: '/api/drafts/draft-2/input-image',
      }),
    );
    await component.onFileSelected({
      target: { files: [preparedImage().originalFile], value: 'selected.png' },
    } as unknown as Event);
    await waitForRestore(fixture);
    oldCandidate.next({
      executionId: 'old-exec',
      state: 'succeeded',
      failureReason: null,
      candidateImageUrl: '/old-candidate.png',
    });

    component.selectTool('candidate-include');
    component.startPointer(pointerEvent(editedCanvas(fixture), 1.5, 1.5));
    expect(api.submitCandidate).toHaveBeenLastCalledWith('draft-2', [{ x: 1, y: 1 }], []);
    expect(component.candidateExecutionId).toBe('exec-1');
    expect(api.getCandidateImage).not.toHaveBeenCalledWith('draft-2', 'old-exec');
  });

  it('サーバーへ永続化された現在の下書きIDを画面起動時に使う', async () => {
    fixture.destroy();
    api.getCurrentDraft.mockReturnValueOnce(
      of(new HttpResponse({ body: { draftId: 'persisted-draft' } })),
    );
    fixture = TestBed.createComponent(MaskEditor);
    fixture.detectChanges();
    await waitForRestore(fixture);

    expect(api.getInputImage).toHaveBeenCalledWith('persisted-draft');
    expect(fixture.componentInstance.draftId).toBe('persisted-draft');
  });

  it('候補受付の409に実行スナップショットがあれば同じ実行IDを照会する', async () => {
    await importImage(fixture);
    api.submitCandidate.mockReturnValueOnce(
      throwError(
        () =>
          new HttpErrorResponse({
            status: 409,
            error: {
              executionId: 'existing-exec',
              state: 'succeeded',
              failureReason: null,
              candidateImageUrl: '/existing-candidate.png',
            },
          }),
      ),
    );
    api.inquireCandidate.mockReturnValueOnce(
      of({
        executionId: 'existing-exec',
        state: 'succeeded',
        failureReason: null,
        candidateImageUrl: '/existing-candidate.png',
      }),
    );
    fixture.componentInstance.selectTool('candidate-include');
    fixture.componentInstance.startPointer(pointerEvent(editedCanvas(fixture), 0.5, 0.5));
    await settle();

    expect(api.inquireCandidate).toHaveBeenCalledWith('draft-1', 'existing-exec');
    expect(fixture.componentInstance.candidateExecutionId).toBe('existing-exec');
    expect(fixture.componentInstance.candidateAvailable).toBe(true);
    expect(fixture.componentInstance.candidatePending).toBe(false);
  });

  it('画像GETの一時失敗では下書きIDを残し同じIDで再試行できる', async () => {
    localStorage.setItem('image-to-3d.mask-editor.current-draft', 'retry-draft');
    api.getInputImage.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 503 })));
    const component = fixture.componentInstance as unknown as {
      openDraft: (id: string) => void;
    };
    component.openDraft('retry-draft');
    expect(localStorage.getItem('image-to-3d.mask-editor.current-draft')).toBe('retry-draft');
    expect(fixture.componentInstance.retryableDraftId).toBe('retry-draft');

    fixture.componentInstance.retryDraftLoad();
    await waitForRestore(fixture);
    expect(api.getInputImage).toHaveBeenLastCalledWith('retry-draft');
    expect(fixture.componentInstance.maskStateReady).toBe(true);
  });

  it('未保存の編集がある場合は別画像への切替を拒否する', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    component.selectTool('brush-add');
    const canvas = editedCanvas(fixture);
    component.startPointer(pointerEvent(canvas, 0.5, 0.5));
    api.saveMask.mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 500 })));
    component.finishPointer(pointerEvent(canvas, 0.5, 0.5));
    const originalDraftId = component.draftId;
    api.createDraft.mockClear();

    await component.onFileSelected({
      target: { files: [preparedImage().originalFile], value: 'selected.png' },
    } as unknown as Event);

    expect(component.draftId).toBe(originalDraftId);
    expect(component.dirty).toBe(true);
    expect(api.createDraft).not.toHaveBeenCalled();
    expect(component.message).toContain('再保存してから');
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('input[type="file"]').disabled).toBe(true);
  });

  it('遅延した起動時の下書き応答で利用者が選んだ新しい画像を上書きしない', async () => {
    fixture.destroy();
    const delayedCurrentDraft = new Subject<HttpResponse<{ draftId: string }>>();
    api.getCurrentDraft.mockReturnValueOnce(delayedCurrentDraft);
    api.createDraft.mockReturnValueOnce(
      of({
        draftId: 'new-draft',
        width: 2,
        height: 2,
        inputImageUrl: '/api/drafts/new-draft/input-image',
      }),
    );
    fixture = TestBed.createComponent(MaskEditor);
    fixture.detectChanges();
    await importImage(fixture);
    expect(fixture.componentInstance.draftId).toBe('new-draft');
    expect(api.getInputImage).toHaveBeenCalledWith('new-draft');

    delayedCurrentDraft.next(new HttpResponse({ body: { draftId: 'old-draft' } }));

    expect(fixture.componentInstance.draftId).toBe('new-draft');
    expect(api.getInputImage).not.toHaveBeenCalledWith('old-draft');
  });

  it('確定応答を失っても編集をロックし同じ下書きとマスクで結果を再確認する', async () => {
    await importImage(fixture);
    const component = fixture.componentInstance;
    api.createDraft.mockClear();
    component.selectAll();
    api.confirm
      .mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 0 })))
      .mockReturnValueOnce(of({ jobId: 'recovered-job', cleanupPending: false }));

    component.confirmMask();
    expect(component.confirmationUncertain).toBe(true);
    expect(component.draftId).toBe('draft-1');
    expect(component.canConfirm).toBe(false);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('input[type="file"]').disabled).toBe(true);
    const firstRequest = api.confirm.mock.calls[0];

    component.clearMask();
    component.undo();
    component.onFileSelected({
      target: { files: [preparedImage().originalFile], value: 'selected.png' },
    } as unknown as Event);
    expect(api.createDraft).not.toHaveBeenCalled();
    expect(component.draftId).toBe('draft-1');

    component.retryConfirmation();
    const retry = api.confirm.mock.calls[1];
    expect(retry[0]).toBe(firstRequest[0]);
    expect(retry[1]).toBe(firstRequest[1]);
    expect(component.draftId).toBe('');
    expect(component.message).toContain('recovered-job');
  });
});

async function importImage(fixture: ComponentFixture<MaskEditor>): Promise<void> {
  const file = preparedImage().originalFile;
  const input = { files: [file], value: 'selected.png' };
  await fixture.componentInstance.onFileSelected({ target: input } as unknown as Event);
  await waitForRestore(fixture);
  fixture.detectChanges();
}

async function waitForRestore(fixture: ComponentFixture<MaskEditor>): Promise<void> {
  for (let attempt = 0; attempt < 50; attempt++) {
    const component = fixture.componentInstance;
    if (component.maskStateReady || component.message.includes('安全のため')) return;
    await new Promise((resolve) => setTimeout(resolve, 1));
  }
  throw new Error('マスク復元が完了しませんでした');
}

function preparedImage(): PreparedDraftImage & { animated: boolean } {
  return {
    originalFile: new File(['original'], 'photo.png', { type: 'image/png' }),
    orientedPng: new Blob(['oriented'], { type: 'image/png' }),
    width: 2,
    height: 2,
    animated: false,
  };
}

function grayPng(width: number, height: number, data: number[]): Blob {
  const encoded = encode({ width, height, data: Uint8Array.from(data), channels: 1, depth: 8 });
  return new Blob(
    [
      encoded.buffer.slice(
        encoded.byteOffset,
        encoded.byteOffset + encoded.byteLength,
      ) as ArrayBuffer,
    ],
    { type: 'image/png' },
  );
}

function rgbaPng(width: number, height: number, data: number[]): Blob {
  const encoded = encode({ width, height, data: Uint8Array.from(data), channels: 4, depth: 8 });
  return new Blob(
    [
      encoded.buffer.slice(
        encoded.byteOffset,
        encoded.byteOffset + encoded.byteLength,
      ) as ArrayBuffer,
    ],
    { type: 'image/png' },
  );
}

function editedCanvas(fixture: ComponentFixture<MaskEditor>): HTMLCanvasElement {
  void fixture;
  return { getBoundingClientRect: () => new DOMRect(0, 0, 2, 2) } as HTMLCanvasElement;
}

function pointerEvent(canvas: HTMLCanvasElement, clientX: number, clientY: number): PointerEvent {
  return {
    currentTarget: canvas,
    pointerId: 1,
    clientX,
    clientY,
    preventDefault: vi.fn(),
  } as unknown as PointerEvent;
}

function restoreDescriptor(
  target: object,
  key: string,
  descriptor: PropertyDescriptor | undefined,
): void {
  if (descriptor) Object.defineProperty(target, key, descriptor);
  else Reflect.deleteProperty(target, key);
}

function settle(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0));
}
