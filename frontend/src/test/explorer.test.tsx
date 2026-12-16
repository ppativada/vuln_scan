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
const page = (items: unknown[]) => ({ items, total: items.length, limit: 100, offset: 0 });

const V = 'v0000000-0000-0000-0000-000000000000';
const version = {
  id: V, repository_id: 'r1', commit_sha: 'a'.repeat(40), requested_ref: '1.0.0', status: 'ready',
  source_index: { status: 'ready', primary_framework: 'wordpress', finished_at: null },
};
const index = {
  id: 'i1', repository_version_id: V, job_id: null, status: 'ready', extractor_version: '1',
  parser_version: 'v5.10.0', php_version: '8.3.6', primary_framework: 'wordpress', error_message: null,
  started_at: null, finished_at: null,
  frameworks: [{ framework: 'wordpress', score: 40, confidence: 'high', evidence: [{ kind: 'api_call', count: 12 }] }],
  stats: { files: 9, functions: { function: 20, method: 30 }, classes: { class: 4 }, call_sites: 321,
    registrations: { 'wordpress:ajax': 2 }, superglobal_uses: 5, call_targets: { project: 100 }, parse_status: { ok: 9 } },
};
const reg = {
  id: 'reg1', file_id: 'f1', function_id: null, line: 15, framework: 'wordpress', kind: 'ajax_nopriv',
  name: 'acme_lookup', http_methods: null, callback: 'acme_ajax_lookup', callback_function_id: 'fn1',
  callback_resolution: 'exact', confidence: 1, details: { priority: 20 }, file_path: 'acme-plugin.php',
};
const fn = {
  id: 'fn1', file_id: 'f1', class_id: null, parent_function_id: null, kind: 'function', name: 'acme_ajax_lookup',
  fqn: 'acme_ajax_lookup', class_fqn: null, visibility: null, is_static: false, is_abstract: false,
  params: [{ name: 'id', type: 'int', byref: false, variadic: false, default: null }], return_type: null,
  start_line: 55, end_line: 65, metrics: { returns: 1 }, superglobal_reads: 1, file_path: 'acme-plugin.php',
};

afterEach(() => vi.restoreAllMocks());

describe('repository explorer', () => {
  it('shows the index summary from real API data', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith(`/repository-versions/${V}`)) return json(version);
      if (url.endsWith(`/repository-versions/${V}/index`)) return json(index);
      if (url.includes('/dependencies')) return json([]);
      return json(page([]));
    });
    renderAt(`/explorer/${V}`);
    expect(await screen.findByText('321')).toBeInTheDocument();
    expect(screen.getByText('wordpress · high')).toBeInTheDocument();
    expect(await screen.findByText(/No composer.json/)).toBeInTheDocument();
  });

  it('offers to build the index when a version is not indexed', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/index')) return json({ detail: 'This version has not been indexed' }, 404);
      return json({ ...version, source_index: null });
    });
    renderAt(`/explorer/${V}`);
    expect(await screen.findByText('Not indexed')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Build index' })).toBeInTheDocument();
  });

  it('shows a function with its entry points, inputs and resolution confidence', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.includes('/reachability')) return json({ root: 'fn1', direction: 'callees', truncated: false, nodes: [], edges: [], entry_points: [] });
      return json({
        function: fn, attributes: null, annotations: null, entry_points: [reg], registered_here: [], closures: [],
        globals: [{ id: 'g1', file_id: 'f1', function_id: 'fn1', line: 58, kind: 'superglobal', name: '$_GET', key: 'id', file_path: null, function_fqn: null }],
        callers: [],
        callees: [{
          id: 'c1', file_id: 'f1', line: 60, call_kind: 'method', caller_function_id: 'fn1', callee_name: 'get_results',
          callee_class: null, callee_fqn: null, callee_function_id: null, target: 'external', resolution: 'unknown_receiver',
          confidence: 0, receiver: '$wpdb', arguments: null, candidate_count: 0, file_path: 'acme-plugin.php', caller_fqn: 'acme_ajax_lookup',
        }],
      });
    });
    renderAt(`/explorer/${V}/functions/fn1`);
    expect(await screen.findByText('acme_ajax_lookup(int $id)')).toBeInTheDocument();
    expect(screen.getByText('ajax_nopriv')).toBeInTheDocument();
    expect(screen.getByText("L58 $_GET['id']")).toBeInTheDocument();
    expect(screen.getByText('$wpdb->get_results')).toBeInTheDocument();
    expect(screen.getByText('0.0 unknown_receiver')).toBeInTheDocument();
  });

  it('renders analysed source as text, never as HTML', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith('/content'))
        return Promise.resolve(new Response('<?php\n<img src=x onerror=alert(1)>\n', { headers: { 'x-argus-truncated': 'false' } }));
      return json({
        file: { id: 'f1', repository_version_id: V, path: 'evil.php', sha256: 'b'.repeat(64), size_bytes: 10, line_count: 2,
          is_vendor: false, is_test: false, parse_status: 'ok', parse_errors: null, namespaces: null, class_count: 0, function_count: 0 },
        imports: null, classes: [], functions: [], includes: [], included_by: [], registrations: [], globals: [],
      });
    });
    const { container } = renderAt(`/explorer/${V}/files/f1`);
    expect(await screen.findByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
  });
});
