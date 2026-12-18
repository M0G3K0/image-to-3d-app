import { HttpClient } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

/** Reads the exact finalized OBJ version requested by the viewport. */
@Injectable({ providedIn: 'root' })
export class MeshVersionApi {
  constructor(private readonly http: HttpClient) {}

  getVersion(jobId: string, versionId: string): Observable<string> {
    const job = encodeURIComponent(jobId);
    const version = encodeURIComponent(versionId);
    return this.http.get(`/api/jobs/${job}/versions/${version}/mesh`, { responseType: 'text' });
  }
}
