import type {
  Health,
  Job,
  JobStatus,
  Page,
  Project,
  Repository,
  RepositoryVersion,
  Stats,
} from './types';

const BASE = '/api/v1';

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'content-type': 'application/json', ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === 'string') message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join('; ');
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as T;
}

const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: 'POST', body: JSON.stringify(body) });

export const api = {
  health: () => request<Health>('/health'),
  stats: () => request<Stats>('/stats'),
  listProjects: () => request<Page<Project>>('/projects?limit=200'),
  getProject: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (name: string, description?: string) =>
    post<Project>('/projects', { name, description: description || null }),
  listRepositories: (projectId: string) =>
    request<Page<Repository>>(`/projects/${projectId}/repositories?limit=200`),
  getRepository: (id: string) => request<Repository>(`/repositories/${id}`),
  createRepository: (projectId: string, url: string) =>
    post<Repository>(`/projects/${projectId}/repositories`, { url }),
  listVersions: (repositoryId: string) =>
    request<RepositoryVersion[]>(`/repositories/${repositoryId}/versions`),
  ingest: (repositoryId: string, ref: string | null) =>
    post<Job>(`/repositories/${repositoryId}/ingest`, { ref: ref || null }),
  listJobs: (params: { status?: JobStatus; repositoryId?: string } = {}) => {
    const q = new URLSearchParams({ limit: '100' });
    if (params.status) q.set('status', params.status);
    if (params.repositoryId) q.set('repository_id', params.repositoryId);
    return request<Page<Job>>(`/jobs?${q}`);
  },
  getJob: (id: string) => request<Job>(`/jobs/${id}`),
  cancelJob: (id: string) => post<Job>(`/jobs/${id}/cancel`, {}),
};

export const isActive = (s: JobStatus) => s === 'queued' || s === 'running';
