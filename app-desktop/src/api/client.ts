import type { components, operations } from '../types/api.generated';
import type { Job } from '../types/job.generated';
import type { Scene, Storyboard } from '../types/storyboard.generated';
import { ApiClientError } from './errors';

type Schemas = components['schemas'];

export type HealthResponse = Schemas['HealthResponse'];
export type ShutdownResponse = Schemas['ShutdownResponse'];
export type CatalogResponse = Schemas['CatalogResponse'];
export type CatalogReloadResponse = Schemas['CatalogReloadResponse'];
export type StylePackImportResponse = Schemas['StylePackImportResponse'];
export type Project = Schemas['Project'];
export type ProjectListResponse = Schemas['ProjectListResponse'];
export type CreateProjectRequest = Schemas['CreateProjectRequest'];
export type UpdateProjectRequest = Schemas['UpdateProjectRequest'];
export type GenerateScriptRequest = Schemas['GenerateScriptRequest'];
export type UpdateSceneRequest = Schemas['UpdateSceneRequest'];
export type RegenerateSceneRequest = Schemas['RegenerateSceneRequest'];
export type CreateJobRequest = Schemas['CreateJobRequest'];
export type ListJobsQuery = operations['listJobs']['parameters']['query'];

export interface JobListResponse {
  schema_version: '1.0.0';
  items: Job[];
}

export interface SceneListResponse {
  schema_version: '1.0.0';
  project_id: string;
  items: Scene[];
}

export interface StudioApiClientConfig {
  baseUrl: string;
  token: string;
}

interface ErrorResponseShape {
  code: string;
  message: string;
  details?: string | null;
}

function isErrorResponseShape(value: unknown): value is ErrorResponseShape {
  if (typeof value !== 'object' || value === null) return false;
  const record = value as Record<string, unknown>;
  return typeof record.code === 'string' && typeof record.message === 'string';
}

function toApiClientError(status: number, body: unknown): ApiClientError {
  if (isErrorResponseShape(body)) {
    return new ApiClientError(status, body.code, body.message, body.details ?? null);
  }
  const message =
    typeof body === 'string' && body.length > 0
      ? body
      : `Solicitud fallida con estado HTTP ${status}`;
  return new ApiClientError(status, 'HTTP_ERROR', message, null);
}

function parseBody(text: string): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

/**
 * Cliente REST del motor local. Cubre todas las operaciones de
 * `contracts/openapi.yaml` (excepto `GET /projects/{id}/media`, que se expone
 * como URL mediante {@link StudioApiClient.buildMediaUrl}).
 */
export class StudioApiClient {
  private readonly baseUrl: string;
  private readonly token: string;

  constructor(config: StudioApiClientConfig) {
    this.baseUrl = config.baseUrl.replace(/\/+$/, '');
    this.token = config.token;
  }

  /**
   * Construye la URL de streaming de un WAV o MP4 del workspace del proyecto.
   * Usa `?path=<enc>&token=<enc>` para elementos `<Audio>`/`<video>` que no
   * pueden adjuntar cabecera `Authorization`.
   */
  buildMediaUrl(projectId: string, relativePath: string): string {
    const path = encodeURIComponent(relativePath);
    const token = encodeURIComponent(this.token);
    return `${this.baseUrl}/projects/${encodeURIComponent(projectId)}/media?path=${path}&token=${token}`;
  }

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers);
    headers.set('Authorization', `Bearer ${this.token}`);
    const hasBody = init?.body !== undefined && init?.body !== null;
    const isFormData = typeof FormData !== 'undefined' && init?.body instanceof FormData;
    if (hasBody && !isFormData && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }

    const response = await fetch(`${this.baseUrl}${path}`, { ...init, headers });

    if (response.status === 204) {
      return undefined as T;
    }

    const body = parseBody(await response.text());
    if (!response.ok) {
      throw toApiClientError(response.status, body);
    }
    return body as T;
  }

  getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>('/health');
  }

  postShutdown(): Promise<ShutdownResponse> {
    return this.request<ShutdownResponse>('/shutdown', { method: 'POST' });
  }

  getCatalog(): Promise<CatalogResponse> {
    return this.request<CatalogResponse>('/catalog');
  }

  reloadCatalog(): Promise<CatalogReloadResponse> {
    return this.request<CatalogReloadResponse>('/catalog/reload', { method: 'POST' });
  }

  importStylePack(file: File | Blob, filename?: string): Promise<StylePackImportResponse> {
    const form = new FormData();
    const resolvedName =
      filename ??
      (typeof File !== 'undefined' && file instanceof File && file.name
        ? file.name
        : 'style.json');
    form.append('file', file, resolvedName);
    return this.request<StylePackImportResponse>('/catalog/style-packs:import', {
      method: 'POST',
      body: form,
    });
  }

  listProjects(): Promise<ProjectListResponse> {
    return this.request<ProjectListResponse>('/projects');
  }

  createProject(body: CreateProjectRequest): Promise<Project> {
    return this.request<Project>('/projects', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  getProject(projectId: string): Promise<Project> {
    return this.request<Project>(`/projects/${encodeURIComponent(projectId)}`);
  }

  updateProject(projectId: string, body: UpdateProjectRequest): Promise<Project> {
    return this.request<Project>(`/projects/${encodeURIComponent(projectId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
  }

  deleteProject(projectId: string): Promise<void> {
    return this.request<void>(`/projects/${encodeURIComponent(projectId)}`, {
      method: 'DELETE',
    });
  }

  uploadProjectCover(projectId: string, file: Blob): Promise<Project> {
    const contentType = file.type || 'application/octet-stream';
    return this.request<Project>(`/projects/${encodeURIComponent(projectId)}/cover`, {
      method: 'POST',
      headers: { 'Content-Type': contentType },
      body: file,
    });
  }

  deleteProjectCover(projectId: string): Promise<Project> {
    return this.request<Project>(`/projects/${encodeURIComponent(projectId)}/cover`, {
      method: 'DELETE',
    });
  }

  generateProjectScript(projectId: string, body?: GenerateScriptRequest): Promise<Job> {
    return this.request<Job>(`/projects/${encodeURIComponent(projectId)}/script:generate`, {
      method: 'POST',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  }

  importProjectScript(projectId: string, storyboard: Storyboard): Promise<Project> {
    return this.request<Project>(
      `/projects/${encodeURIComponent(projectId)}/script:import`,
      {
        method: 'POST',
        body: JSON.stringify(storyboard),
      },
    );
  }

  listProjectScenes(projectId: string): Promise<SceneListResponse> {
    return this.request<SceneListResponse>(
      `/projects/${encodeURIComponent(projectId)}/scenes`,
    );
  }

  updateScene(projectId: string, sceneId: string, body: UpdateSceneRequest): Promise<Scene> {
    return this.request<Scene>(
      `/projects/${encodeURIComponent(projectId)}/scenes/${encodeURIComponent(sceneId)}`,
      { method: 'PATCH', body: JSON.stringify(body) },
    );
  }

  regenerateScene(
    projectId: string,
    sceneId: string,
    body?: RegenerateSceneRequest,
  ): Promise<Job> {
    return this.request<Job>(
      `/projects/${encodeURIComponent(projectId)}/scenes/${encodeURIComponent(sceneId)}/regenerate`,
      { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) },
    );
  }

  listJobs(query?: ListJobsQuery): Promise<JobListResponse> {
    const params = new URLSearchParams();
    if (query?.project_id) params.set('project_id', query.project_id);
    if (query?.status) params.set('status', query.status);
    const qs = params.toString();
    return this.request<JobListResponse>(`/jobs${qs ? `?${qs}` : ''}`);
  }

  createJob(body: CreateJobRequest): Promise<Job> {
    return this.request<Job>('/jobs', { method: 'POST', body: JSON.stringify(body) });
  }

  getJob(jobId: string): Promise<Job> {
    return this.request<Job>(`/jobs/${encodeURIComponent(jobId)}`);
  }

  cancelJob(jobId: string): Promise<Job> {
    return this.request<Job>(`/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
  }

  retryJob(jobId: string): Promise<Job> {
    return this.request<Job>(`/jobs/${encodeURIComponent(jobId)}/retry`, { method: 'POST' });
  }
}
