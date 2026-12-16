import { MantineProvider } from '@mantine/core';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } }));

afterEach(() => vi.restoreAllMocks());

describe('dashboard', () => {
  it('shows real stats from the API on the overview', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/health'))
        return json({ status: 'ok', version: '0.1.0', components: [{ name: 'postgres', ok: true, detail: null }] });
      if (url.endsWith('/stats'))
        return json({ projects: 3, repositories: 7, repository_versions: 11, indexed_versions: 4, jobs_by_status: { failed: 2 } });
      return json({ items: [], total: 0, limit: 100, offset: 0 });
    });
    renderAt('/');
    expect(await screen.findByText('11')).toBeInTheDocument();
    expect(screen.getByText('postgres ok')).toBeInTheDocument();
  });

  it('shows the API error instead of fake data when the backend is down', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => json({ detail: 'boom' }, 500));
    renderAt('/projects');
    expect(await screen.findByText('boom')).toBeInTheDocument();
  });

  it('marks future-milestone pages as not implemented', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() => json({}));
    renderAt('/findings');
    expect(await screen.findByText('Planned for Milestone 3')).toBeInTheDocument();
  });

  it('renders job stages and the failure reason', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() =>
      json({
        id: 'abcdef12-0000-0000-0000-000000000000', job_type: 'ingest_repository', status: 'failed',
        project_id: 'p', repository_id: 'r', repository_version_id: null, parameters: { ref: 'nope' },
        result: null, progress: 15, current_stage: null, cancel_requested: false,
        error_message: "Ref 'nope' was not found", created_at: '2026-01-01T00:00:00Z',
        started_at: '2026-01-01T00:00:00Z', finished_at: '2026-01-01T00:00:01Z',
        stages: [
          { name: 'validate_source', position: 0, status: 'succeeded', message: 'ok', details: null, started_at: null, finished_at: null },
          { name: 'resolve_ref', position: 1, status: 'failed', message: 'not found', details: null, started_at: null, finished_at: null },
        ],
      }),
    );
    renderAt('/jobs/abcdef12-0000-0000-0000-000000000000');
    expect(await screen.findByText("Ref 'nope' was not found")).toBeInTheDocument();
    expect(screen.getByText('resolve_ref')).toBeInTheDocument();
  });
});
