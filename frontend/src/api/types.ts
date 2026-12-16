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
  source_index: { status: IndexStatus; primary_framework: string | null; finished_at: string | null } | null;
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
  indexed_versions: number;
  jobs_by_status: Partial<Record<JobStatus, number>>;
}

// ---- source index (Milestone 2); mirrors backend/argus/schemas/source.py

export type IndexStatus = 'running' | 'ready' | 'failed';
export type CallTarget = 'project' | 'internal' | 'external' | 'unknown';

export interface FrameworkDetection {
  framework: string;
  score: number;
  confidence: 'high' | 'medium' | 'low';
  evidence: { kind: string; count: number }[];
}

export interface SourceIndex {
  id: string;
  repository_version_id: string;
  job_id: string | null;
  status: IndexStatus;
  extractor_version: string | null;
  parser_version: string | null;
  php_version: string | null;
  stats: Record<string, unknown> | null;
  frameworks: FrameworkDetection[] | null;
  primary_framework: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface SourceIndexListItem extends SourceIndex {
  project_id: string;
  repository_id: string;
  repository_name: string;
  repository_owner: string | null;
  commit_sha: string;
  requested_ref: string | null;
}

export interface SourceFile {
  id: string;
  repository_version_id: string;
  path: string;
  sha256: string;
  size_bytes: number;
  line_count: number | null;
  is_vendor: boolean;
  is_test: boolean;
  parse_status: 'ok' | 'partial' | 'error' | 'skipped';
  parse_errors: { message: string; line: number | null }[] | null;
  namespaces: string[] | null;
  class_count: number;
  function_count: number;
}

export interface SourceClass {
  id: string;
  file_id: string;
  kind: 'class' | 'interface' | 'trait' | 'enum';
  name: string | null;
  fqn: string;
  namespace: string | null;
  extends: string[];
  implements: string[];
  traits: string[];
  is_abstract: boolean;
  is_final: boolean;
  is_anonymous: boolean;
  start_line: number;
  end_line: number;
  file_path: string | null;
}

export interface Param {
  name: string | null;
  type: string | null;
  byref: boolean;
  variadic: boolean;
  default: Record<string, unknown> | null;
}

export interface SourceFunction {
  id: string;
  file_id: string;
  class_id: string | null;
  parent_function_id: string | null;
  kind: 'function' | 'method' | 'closure' | 'arrow_function';
  name: string | null;
  fqn: string;
  class_fqn: string | null;
  visibility: string | null;
  is_static: boolean;
  is_abstract: boolean;
  params: Param[];
  return_type: string | null;
  start_line: number;
  end_line: number;
  metrics: Record<string, number> | null;
  superglobal_reads: number;
  file_path: string | null;
}

export interface CallSite {
  id: string;
  file_id: string;
  line: number;
  call_kind: 'function' | 'method' | 'static' | 'new' | 'callback';
  caller_function_id: string | null;
  callee_name: string | null;
  callee_class: string | null;
  callee_fqn: string | null;
  callee_function_id: string | null;
  target: CallTarget;
  resolution: string;
  confidence: number;
  receiver: string | null;
  arguments: Record<string, unknown>[] | null;
  candidate_count: number | null;
  file_path: string | null;
  caller_fqn: string | null;
}

export interface Registration {
  id: string;
  file_id: string;
  function_id: string | null;
  line: number;
  framework: string;
  kind: string;
  name: string | null;
  http_methods: string[] | null;
  callback: string | null;
  callback_function_id: string | null;
  callback_resolution: string | null;
  confidence: number;
  details: Record<string, unknown> | null;
  file_path: string | null;
}

export interface Include {
  id: string;
  file_id: string;
  function_id: string | null;
  line: number;
  kind: string;
  template: string | null;
  resolved_file_id: string | null;
  resolution: string;
  confidence: number;
  file_path: string | null;
  resolved_path: string | null;
}

export interface GlobalUse {
  id: string;
  file_id: string;
  function_id: string | null;
  line: number;
  kind: 'superglobal' | 'global';
  name: string;
  key: string | null;
  file_path: string | null;
  function_fqn: string | null;
}

export interface Dependency {
  id: string;
  name: string;
  constraint: string | null;
  locked_version: string | null;
  is_dev: boolean;
  is_direct: boolean;
  is_platform: boolean;
  package_type: string | null;
  license: string[] | null;
  required_by: string[] | null;
}

export interface FileDetail {
  file: SourceFile;
  imports: { kind: string; name: string; alias: string }[] | null;
  classes: SourceClass[];
  functions: SourceFunction[];
  includes: Include[];
  included_by: Include[];
  registrations: Registration[];
  globals: GlobalUse[];
}

export interface FunctionDetail {
  function: SourceFunction;
  attributes: { name: string }[] | null;
  annotations: { name: string; text: string }[] | null;
  callers: CallSite[];
  callees: CallSite[];
  entry_points: Registration[];
  registered_here: Registration[];
  globals: GlobalUse[];
  closures: SourceFunction[];
}

export interface GraphNode {
  id: string;
  function_id: string | null;
  label: string;
  kind: string;
  depth: number;
  file_path: string | null;
  line: number | null;
}

export interface Reachability {
  root: string;
  direction: 'callers' | 'callees';
  truncated: boolean;
  nodes: GraphNode[];
  edges: { source: string; target: string; kind: string; line: number | null; confidence: number; resolution: string }[];
  entry_points: Registration[];
}

export interface SearchResult {
  query: string;
  files: SourceFile[];
  classes: SourceClass[];
  functions: SourceFunction[];
  call_sites: number;
}
