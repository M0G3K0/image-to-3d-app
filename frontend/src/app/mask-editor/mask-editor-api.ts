import { HttpClient, HttpResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import { PreparedDraftImage } from './image-import';

export interface DraftImageCreated {
  draftId: string;
  width: number;
  height: number;
  inputImageUrl: string;
}

export interface CurrentDraftResponse {
  draftId: string;
}

export interface MaskPoint {
  x: number;
  y: number;
}

export interface MaskCandidateResponse {
  executionId: string;
  state: 'running' | 'succeeded' | 'failed' | 'unknown';
  failureReason: string | null;
  candidateImageUrl: string | null;
}

export interface ConfirmDraftResponse {
  jobId: string;
  cleanupPending: boolean;
}

export interface DraftAnnotationResponse {
  annotation: string | null;
}

@Injectable({ providedIn: 'root' })
export class MaskEditorApi {
  constructor(private readonly http: HttpClient) {}

  createDraftFromJob(jobId: string): Observable<DraftImageCreated> {
    return this.http.post<DraftImageCreated>(`/api/drafts/from-job/${jobId}`, {});
  }

  createDraft(prepared: PreparedDraftImage): Observable<DraftImageCreated> {
    const form = new FormData();
    form.append('originalFile', prepared.originalFile, prepared.originalFile.name);
    form.append('orientedImagePng', prepared.orientedPng, 'oriented-input.png');
    form.append('width', String(prepared.width));
    form.append('height', String(prepared.height));
    return this.http.post<DraftImageCreated>('/api/drafts', form);
  }

  getCurrentDraft(): Observable<HttpResponse<CurrentDraftResponse>> {
    return this.http.get<CurrentDraftResponse>('/api/drafts/current', { observe: 'response' });
  }

  getInputImage(draftId: string): Observable<HttpResponse<Blob>> {
    return this.http.get(`/api/drafts/${draftId}/input-image`, {
      observe: 'response',
      responseType: 'blob',
    });
  }

  restoreMask(draftId: string): Observable<HttpResponse<Blob>> {
    return this.http.get(`/api/drafts/${draftId}/mask-state`, {
      observe: 'response',
      responseType: 'blob',
    });
  }

  getAnnotation(draftId: string): Observable<DraftAnnotationResponse> {
    return this.http.get<DraftAnnotationResponse>(`/api/drafts/${draftId}/annotation`);
  }

  saveAnnotation(draftId: string, annotation: string): Observable<DraftAnnotationResponse> {
    return this.http.put<DraftAnnotationResponse>(`/api/drafts/${draftId}/annotation`, {
      annotation,
    });
  }

  saveMask(draftId: string, png: Blob): Observable<void> {
    return this.http.put<void>(`/api/drafts/${draftId}/mask-state`, png, {
      headers: { 'Content-Type': 'image/png' },
    });
  }

  submitCandidate(
    draftId: string,
    includePoints: MaskPoint[],
    excludePoints: MaskPoint[],
  ): Observable<MaskCandidateResponse> {
    return this.http.post<MaskCandidateResponse>(`/api/drafts/${draftId}/mask-candidates`, {
      includePoints: includePoints.map(({ x, y }) => [x, y]),
      excludePoints: excludePoints.map(({ x, y }) => [x, y]),
    });
  }

  inquireCandidate(draftId: string, executionId: string): Observable<MaskCandidateResponse> {
    return this.http.get<MaskCandidateResponse>(
      `/api/drafts/${draftId}/mask-candidates/${executionId}`,
    );
  }

  getCandidateImage(draftId: string, executionId: string): Observable<Blob> {
    return this.http.get(`/api/drafts/${draftId}/mask-candidates/${executionId}/image`, {
      responseType: 'blob',
    });
  }

  confirm(draftId: string, png: Blob): Observable<ConfirmDraftResponse> {
    return this.http.post<ConfirmDraftResponse>(`/api/drafts/${draftId}/confirm`, png, {
      headers: { 'Content-Type': 'image/png' },
    });
  }
}
