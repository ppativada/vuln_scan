// Mirrors backend/argus/schemas/api.py. Keep in sync.
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type StageStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped' | 'cancelled';

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Project {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  created_at: string;
  updated_at: string;
  repository_count: number;
}

export interface Repository {
  id: string;
  project_id: string;
  source_type: string;
  url: string;
  canonical_url: string;
  host: string | null;
  owner: string | null;
  name: string;
  primary_language: string | null;
  framework: string | null;
  license: string | null;
  last_ingested_at: string | null;
  created_at: string;
}

export interface FrameworkEvidence {
  framework: string;
  source: string;
  reason: string;
}

export interface RepositoryVersion {
  id: string;
  repository_id: string;
  commit_sha: string;
  tree_sha: string | null;
  requested_ref: string | null;
  ref_type: 'commit' | 'tag' | 'branch' | 'head';
  release_version: string | null;
  commit_date: string | null;
  commit_author: string | null;
  commit_subject: string | null;
  status: 'pending' | 'ready' | 'failed';
  storage_path: string | null;
  size_bytes: number | null;
  file_count: number | null;
  php_file_count: number | null;
  primary_language: string | null;
  language_stats: Record<string, { files: number; bytes: number }> | null;
  framework: string | null;
  framework_evidence: FrameworkEvidence[] | null;
  license: string | null;
  php_version_constraint: string | null;
  composer_metadata: Record<string, unknown> | null;
  ingested_at: string | null;
}

export interface Stage {
  name: string;
  position: number;
  status: StageStatus;
  message: string | null;
  details: Record<string, unknown> | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface Job {
  id: string;
  job_type: string;
  status: JobStatus;
  project_id: string;
  repository_id: string | null;
  repository_version_id: string | null;
  parameters: Record<string, unknown>;
  result: Record<string, unknown> | null;
  progress: number;
  current_stage: string | null;
  cancel_requested: boolean;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  stages: Stage[];
}

export interface Health {
  status: string;
  version: string;
  components: { name: string; ok: boolean; detail: string | null }[];
}

export interface Stats {
  projects: number;
  repositories: number;
  repository_versions: number;
  jobs_by_status: Partial<Record<JobStatus, number>>;
}
