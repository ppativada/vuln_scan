import type {
  CallSite,
  Dependency,
  FileDetail,
  FunctionDetail,
  GlobalUse,
  Reachability,
  Registration,
  SearchResult,
  SourceClass,
  SourceFile,
  SourceFunction,
  SourceIndex,
  SourceIndexListItem,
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

export type Query = Record<string, string | number | boolean | null | undefined>;

function qs(params: Query): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : '';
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
  getVersion: (id: string) => request<RepositoryVersion>(`/repository-versions/${id}`),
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

  // source index (Milestone 2)
  startIndex: (versionId: string) => post<Job>(`/repository-versions/${versionId}/index`, {}),
  getIndex: (versionId: string) => request<SourceIndex>(`/repository-versions/${versionId}/index`),
  listIndexes: () => request<Page<SourceIndexListItem>>('/source-indexes?limit=200'),
  listFiles: (versionId: string, p: Query) =>
    request<Page<SourceFile>>(`/repository-versions/${versionId}/files${qs(p)}`),
  getFile: (id: string) => request<FileDetail>(`/source-files/${id}`),
  getFileContent: async (id: string) => {
    const res = await fetch(`${BASE}/source-files/${id}/content`);
    if (!res.ok) throw new ApiError(res.status, `${res.status} ${res.statusText}`);
    return { text: await res.text(), truncated: res.headers.get('x-argus-truncated') === 'true' };
  },
  listClasses: (versionId: string, p: Query) =>
    request<Page<SourceClass>>(`/repository-versions/${versionId}/classes${qs(p)}`),
  listFunctions: (versionId: string, p: Query) =>
    request<Page<SourceFunction>>(`/repository-versions/${versionId}/functions${qs(p)}`),
  getFunction: (id: string) => request<FunctionDetail>(`/source-functions/${id}`),
  reachability: (id: string, p: Query) => request<Reachability>(`/source-functions/${id}/reachability${qs(p)}`),
  listCalls: (versionId: string, p: Query) =>
    request<Page<CallSite>>(`/repository-versions/${versionId}/calls${qs(p)}`),
  listEntryPoints: (versionId: string, p: Query) =>
    request<Page<Registration>>(`/repository-versions/${versionId}/entry-points${qs(p)}`),
  listInputs: (versionId: string, p: Query) =>
    request<Page<GlobalUse>>(`/repository-versions/${versionId}/inputs${qs(p)}`),
  listDependencies: (versionId: string) => request<Dependency[]>(`/repository-versions/${versionId}/dependencies`),
  search: (versionId: string, q: string) =>
    request<SearchResult>(`/repository-versions/${versionId}/search${qs({ q })}`),
};

export const isActive = (s: JobStatus) => s === 'queued' || s === 'running';
