import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

export interface CurrentMeshVersionResponse {
  currentVersionId: string | null;
}

/** 同一オリジンAPIで保存済み現在版を読み、undo/redoで移動する。 */
@Injectable({ providedIn: 'root' })
export class MeshVersionHistoryApi {
  constructor(private readonly http: HttpClient) {}

  getCurrentVersion(jobId: string): Observable<CurrentMeshVersionResponse> {
    const job = encodeURIComponent(jobId);
    return this.http.get<CurrentMeshVersionResponse>(`/api/jobs/${job}/current-version`);
  }

  undo(jobId: string): Observable<CurrentMeshVersionResponse> {
    return this.move(jobId, 'undo');
  }

  redo(jobId: string): Observable<CurrentMeshVersionResponse> {
    return this.move(jobId, 'redo');
  }

  private move(jobId: string, action: 'undo' | 'redo'): Observable<CurrentMeshVersionResponse> {
    const job = encodeURIComponent(jobId);
    return this.http.post<CurrentMeshVersionResponse>(`/api/jobs/${job}/${action}`, {});
  }
}
