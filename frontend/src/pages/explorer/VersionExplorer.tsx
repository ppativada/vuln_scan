import {
  Alert, Anchor, Badge, Button, Card, Checkbox, Code, Group, Pagination, SegmentedControl, SimpleGrid, Stack,
  Table, Tabs, Text, TextInput, Title,
} from '@mantine/core';
import { useDebouncedValue } from '@mantine/hooks';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { api, ApiError } from '../../api/client';
import type { SourceIndex } from '../../api/types';
import { QueryState } from '../../components/QueryState';
import { formatDate, shortSha } from '../../components/format';
import { CallTable, FileLink, FnLink, RegistrationTable } from './common';

const PAGE = 100;

function Num({ label, value }: { label: string; value: unknown }) {
  return (
    <Card withBorder padding="sm">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600}>{label}</Text>
      <Text fw={700}>{value === undefined || value === null ? '—' : String(value)}</Text>
    </Card>
  );
}

const sum = (o: unknown) => Object.values((o ?? {}) as Record<string, number>).reduce((a, b) => a + b, 0);

function Summary({ versionId, idx }: { versionId: string; idx: SourceIndex }) {
  const s = idx.stats ?? {};
  const deps = useQuery({ queryKey: ['deps', versionId], queryFn: () => api.listDependencies(versionId) });
  const targets = (s.call_targets ?? {}) as Record<string, number>;
  return (
    <Stack>
      <SimpleGrid cols={{ base: 2, md: 6 }}>
        <Num label="PHP files" value={s.files} />
        <Num label="Classes etc." value={sum(s.classes)} />
        <Num label="Functions + methods" value={sum(s.functions)} />
        <Num label="Call sites" value={s.call_sites} />
        <Num label="Entry points" value={sum(s.registrations)} />
        <Num label="Superglobal reads" value={s.superglobal_uses} />
      </SimpleGrid>
      <Text size="sm">
        Call targets: {targets.project ?? 0} resolved to project code, {targets.internal ?? 0} PHP built-ins,{' '}
        {targets.external ?? 0} external (framework or dependency), {targets.unknown ?? 0} unresolved (dynamic or ambiguous).
        Parse status: {Object.entries((s.parse_status ?? {}) as Record<string, number>).map(([k, v]) => `${k} ${v}`).join(', ')}.
      </Text>
      <Title order={5}>Frameworks (AST evidence + manifest hints)</Title>
      {(idx.frameworks ?? []).length === 0 && <Text c="dimmed" size="sm">None detected.</Text>}
      {(idx.frameworks ?? []).map((f) => (
        <Text key={f.framework} size="sm">
          <Badge color={f.confidence === 'high' ? 'green' : f.confidence === 'medium' ? 'yellow' : 'gray'} mr="xs">
            {f.framework} · {f.confidence}
          </Badge>
          {f.evidence.map((e) => `${e.kind} ×${e.count}`).join(', ')}
        </Text>
      ))}
      <Title order={5}>Composer dependencies</Title>
      <QueryState isLoading={deps.isLoading} error={deps.error}>
        {deps.data?.length === 0 ? (
          <Text c="dimmed" size="sm">No composer.json / composer.lock in the repository root.</Text>
        ) : (
          <Table fz="sm" striped>
            <Table.Thead>
              <Table.Tr><Table.Th>Package</Table.Th><Table.Th>Constraint</Table.Th><Table.Th>Locked</Table.Th><Table.Th>Scope</Table.Th><Table.Th>Required by</Table.Th></Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {deps.data?.map((d) => (
                <Table.Tr key={d.id}>
                  <Table.Td><Code>{d.name}</Code></Table.Td>
                  <Table.Td>{d.constraint ?? '—'}</Table.Td>
                  <Table.Td>{d.locked_version ?? '—'}</Table.Td>
                  <Table.Td>{[d.is_direct ? 'direct' : 'transitive', d.is_dev ? 'dev' : null, d.is_platform ? 'platform' : null].filter(Boolean).join(', ')}</Table.Td>
                  <Table.Td>{d.required_by?.join(', ') ?? ''}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </QueryState>
      <Text size="xs" c="dimmed">
        nikic/php-parser {idx.parser_version} on PHP {idx.php_version}, extractor v{idx.extractor_version} ·{' '}
        indexed in {String(s.duration_seconds ?? '?')} s, {String((s.parse_cache as Record<string, number> | undefined)?.reused ?? 0)} files reused from the content cache
      </Text>
    </Stack>
  );
}

function Pager({ total, page, setPage }: { total: number; page: number; setPage: (n: number) => void }) {
  const pages = Math.ceil(total / PAGE);
  return pages > 1 ? <Pagination total={pages} value={page} onChange={setPage} size="sm" /> : null;
}

function FilesTab({ versionId }: { versionId: string }) {
  const [q, setQ] = useState('');
  const [vendor, setVendor] = useState(false);
  const [page, setPage] = useState(1);
  const [dq] = useDebouncedValue(q, 300);
  const files = useQuery({
    queryKey: ['files', versionId, dq, vendor, page],
    queryFn: () => api.listFiles(versionId, { q: dq, include_vendor: vendor, limit: PAGE, offset: (page - 1) * PAGE }),
    placeholderData: keepPreviousData,
  });
  return (
    <Stack>
      <Group>
        <TextInput placeholder="Filter by path" value={q} onChange={(e) => { setQ(e.currentTarget.value); setPage(1); }} w={360} />
        <Checkbox label="Include vendored code" checked={vendor} onChange={(e) => setVendor(e.currentTarget.checked)} />
        <Text size="sm" c="dimmed">{files.data?.total ?? 0} files</Text>
      </Group>
      <QueryState isLoading={files.isLoading} error={files.error}>
        <Table fz="sm" striped highlightOnHover>
          <Table.Thead>
            <Table.Tr><Table.Th>Path</Table.Th><Table.Th>Lines</Table.Th><Table.Th>Classes</Table.Th><Table.Th>Functions</Table.Th><Table.Th>Parse</Table.Th></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {files.data?.items.map((f) => (
              <Table.Tr key={f.id}>
                <Table.Td>
                  <FileLink versionId={versionId} fileId={f.id} path={f.path} />
                  {f.is_vendor && <Badge size="xs" ml="xs" variant="outline">vendor</Badge>}
                  {f.is_test && <Badge size="xs" ml="xs" variant="outline" color="gray">test</Badge>}
                </Table.Td>
                <Table.Td>{f.line_count}</Table.Td>
                <Table.Td>{f.class_count}</Table.Td>
                <Table.Td>{f.function_count}</Table.Td>
                <Table.Td>
                  <Badge size="xs" color={f.parse_status === 'ok' ? 'green' : f.parse_status === 'partial' ? 'yellow' : 'red'} variant="light">
                    {f.parse_status}
                  </Badge>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        <Pager total={files.data?.total ?? 0} page={page} setPage={setPage} />
      </QueryState>
    </Stack>
  );
}

function SymbolsTab({ versionId }: { versionId: string }) {
  const [q, setQ] = useState('');
  const [inputs, setInputs] = useState(false);
  const [page, setPage] = useState(1);
  const [dq] = useDebouncedValue(q, 300);
  const fns = useQuery({
    queryKey: ['functions', versionId, dq, inputs, page],
    queryFn: () =>
      api.listFunctions(versionId, { q: dq, reads_superglobals: inputs ? true : null, limit: PAGE, offset: (page - 1) * PAGE }),
    placeholderData: keepPreviousData,
  });
  const classes = useQuery({
    queryKey: ['classes', versionId, dq],
    queryFn: () => api.listClasses(versionId, { q: dq, limit: 50 }),
    enabled: dq.length >= 2,
  });
  return (
    <Stack>
      <Group>
        <TextInput placeholder="Function, method or class name (e.g. Repo::save)" value={q} onChange={(e) => { setQ(e.currentTarget.value); setPage(1); }} w={420} />
        <Checkbox label="Only functions reading $_GET/$_POST/..." checked={inputs} onChange={(e) => setInputs(e.currentTarget.checked)} />
      </Group>
      {dq.length >= 2 && (classes.data?.items.length ?? 0) > 0 && (
        <Card withBorder padding="sm">
          <Text size="sm" fw={600}>Classes</Text>
          {classes.data?.items.map((c) => (
            <Text key={c.id} size="sm">
              <Badge size="xs" variant="light" mr="xs">{c.kind}</Badge>
              <FileLink versionId={versionId} fileId={c.file_id} path={c.fqn} line={c.start_line} />
              {c.extends.length > 0 && <Text span size="xs" c="dimmed"> extends {c.extends.join(', ')}</Text>}
            </Text>
          ))}
        </Card>
      )}
      <QueryState isLoading={fns.isLoading} error={fns.error}>
        <Text size="sm" c="dimmed">{fns.data?.total ?? 0} functions and methods</Text>
        <Table fz="sm" striped highlightOnHover>
          <Table.Thead>
            <Table.Tr><Table.Th>Function</Table.Th><Table.Th>Kind</Table.Th><Table.Th>Inputs read</Table.Th><Table.Th>Defined in</Table.Th></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {fns.data?.items.map((f) => (
              <Table.Tr key={f.id}>
                <Table.Td><FnLink versionId={versionId} id={f.id} label={f.fqn} /></Table.Td>
                <Table.Td>{f.visibility ? `${f.visibility} ` : ''}{f.is_static ? 'static ' : ''}{f.kind}</Table.Td>
                <Table.Td>{f.superglobal_reads || ''}</Table.Td>
                <Table.Td><FileLink versionId={versionId} fileId={f.file_id} path={f.file_path} line={f.start_line} /></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        <Pager total={fns.data?.total ?? 0} page={page} setPage={setPage} />
      </QueryState>
    </Stack>
  );
}

function EntryPointsTab({ versionId }: { versionId: string }) {
  const [q, setQ] = useState('');
  const [dq] = useDebouncedValue(q, 300);
  const [page, setPage] = useState(1);
  const regs = useQuery({
    queryKey: ['entry-points', versionId, dq, page],
    queryFn: () => api.listEntryPoints(versionId, { q: dq, limit: PAGE, offset: (page - 1) * PAGE }),
    placeholderData: keepPreviousData,
  });
  return (
    <Stack>
      <Group>
        <TextInput placeholder="Hook, route or callback" value={q} onChange={(e) => { setQ(e.currentTarget.value); setPage(1); }} w={360} />
        <Text size="sm" c="dimmed">{regs.data?.total ?? 0} entry points</Text>
      </Group>
      <Text size="xs" c="dimmed">
        Registrations as written in the code. Nothing here is a finding: a missing permission callback or nonce is
        only a lead until the full security context is examined (Milestone 3+).
      </Text>
      <QueryState isLoading={regs.isLoading} error={regs.error}>
        <RegistrationTable versionId={versionId} regs={regs.data?.items ?? []} />
        <Pager total={regs.data?.total ?? 0} page={page} setPage={setPage} />
      </QueryState>
    </Stack>
  );
}

function CallsTab({ versionId }: { versionId: string }) {
  const [q, setQ] = useState('');
  const [exact, setExact] = useState('substring');
  const [dq] = useDebouncedValue(q, 300);
  const [page, setPage] = useState(1);
  const calls = useQuery({
    queryKey: ['calls', versionId, dq, exact, page],
    queryFn: () =>
      api.listCalls(versionId, { ...(exact === 'exact' ? { callee: dq } : { q: dq }), limit: PAGE, offset: (page - 1) * PAGE }),
    enabled: dq.length >= 2,
    placeholderData: keepPreviousData,
  });
  return (
    <Stack>
      <Group>
        <TextInput placeholder="Callee, e.g. unserialize, query, include" value={q} onChange={(e) => { setQ(e.currentTarget.value); setPage(1); }} w={360} />
        <SegmentedControl size="xs" value={exact} onChange={setExact} data={['substring', 'exact']} />
        {calls.data && <Text size="sm" c="dimmed">{calls.data.total} call sites</Text>}
      </Group>
      {dq.length < 2 ? (
        <Text c="dimmed" size="sm">Type at least two characters.</Text>
      ) : (
        <QueryState isLoading={calls.isLoading} error={calls.error}>
          <CallTable versionId={versionId} calls={calls.data?.items ?? []} side="callee" />
          <Pager total={calls.data?.total ?? 0} page={page} setPage={setPage} />
        </QueryState>
      )}
    </Stack>
  );
}

function InputsTab({ versionId }: { versionId: string }) {
  const [name, setName] = useState<string>('all');
  const [page, setPage] = useState(1);
  const inputs = useQuery({
    queryKey: ['inputs', versionId, name, page],
    queryFn: () =>
      api.listInputs(versionId, { name: name === 'all' ? null : name, kind: 'superglobal', limit: PAGE, offset: (page - 1) * PAGE }),
    placeholderData: keepPreviousData,
  });
  return (
    <Stack>
      <SegmentedControl
        size="xs" value={name} onChange={(v) => { setName(v); setPage(1); }}
        data={['all', '$_GET', '$_POST', '$_REQUEST', '$_COOKIE', '$_FILES', '$_SERVER', '$_SESSION']}
      />
      <QueryState isLoading={inputs.isLoading} error={inputs.error}>
        <Text size="sm" c="dimmed">{inputs.data?.total ?? 0} reads</Text>
        <Table fz="sm" striped>
          <Table.Thead>
            <Table.Tr><Table.Th>Input</Table.Th><Table.Th>Function</Table.Th><Table.Th>Location</Table.Th></Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {inputs.data?.items.map((g) => (
              <Table.Tr key={g.id}>
                <Table.Td><Code>{g.name}{g.key !== null ? `['${g.key}']` : ''}</Code></Table.Td>
                <Table.Td><FnLink versionId={versionId} id={g.function_id} label={g.function_fqn} /></Table.Td>
                <Table.Td><FileLink versionId={versionId} fileId={g.file_id} path={g.file_path} line={g.line} /></Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        <Pager total={inputs.data?.total ?? 0} page={page} setPage={setPage} />
      </QueryState>
    </Stack>
  );
}

export function VersionExplorer() {
  const { versionId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const version = useQuery({ queryKey: ['version', versionId], queryFn: () => api.getVersion(versionId) });
  const idx = useQuery({
    queryKey: ['index', versionId],
    queryFn: () => api.getIndex(versionId),
    retry: false,
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 2_000 : false),
  });
  const start = useMutation({
    mutationFn: () => api.startIndex(versionId),
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ['index', versionId] });
      navigate(`/jobs/${job.id}`);
    },
  });
  const tab = params.get('tab') ?? 'summary';
  const notIndexed = idx.error instanceof ApiError && idx.error.status === 404;
  const v = version.data;
  return (
    <Stack>
      <Group justify="space-between">
        <div>
          <Title order={2}>Repository Explorer</Title>
          {v && (
            <Text size="sm">
              <Anchor component={Link} to={`/repositories/${v.repository_id}`}>repository</Anchor> · commit{' '}
              <Code>{shortSha(v.commit_sha)}</Code> {v.requested_ref && <Badge size="xs" variant="outline">{v.requested_ref}</Badge>}
              {idx.data && (
                <>
                  {' '}· index <Badge size="xs" color={idx.data.status === 'ready' ? 'green' : idx.data.status === 'failed' ? 'red' : 'blue'}>{idx.data.status}</Badge>{' '}
                  {formatDate(idx.data.finished_at)}
                </>
              )}
            </Text>
          )}
        </div>
        <Button variant="light" loading={start.isPending} onClick={() => start.mutate()} disabled={idx.data?.status === 'running'}>
          {idx.data ? 'Rebuild index' : 'Build index'}
        </Button>
      </Group>
      {start.error && <Alert color="red">{(start.error as Error).message}</Alert>}
      {notIndexed ? (
        <Alert color="gray" title="Not indexed">This version has no source index yet. Use “Build index”.</Alert>
      ) : (
        <QueryState isLoading={idx.isLoading} error={idx.error}>
          {idx.data?.status === 'failed' && <Alert color="red" title="Indexing failed">{idx.data.error_message}</Alert>}
          {idx.data?.status === 'running' && <Alert color="blue">Indexing is running… this page refreshes when it finishes.</Alert>}
          {idx.data?.status === 'ready' && (
            <Tabs value={tab} onChange={(t) => setParams({ tab: t ?? 'summary' })} keepMounted={false}>
              <Tabs.List>
                <Tabs.Tab value="summary">Summary</Tabs.Tab>
                <Tabs.Tab value="files">Files</Tabs.Tab>
                <Tabs.Tab value="symbols">Functions & classes</Tabs.Tab>
                <Tabs.Tab value="entry-points">Entry points</Tabs.Tab>
                <Tabs.Tab value="inputs">Inputs</Tabs.Tab>
                <Tabs.Tab value="calls">Call search</Tabs.Tab>
              </Tabs.List>
              <Tabs.Panel value="summary" pt="md"><Summary versionId={versionId} idx={idx.data} /></Tabs.Panel>
              <Tabs.Panel value="files" pt="md"><FilesTab versionId={versionId} /></Tabs.Panel>
              <Tabs.Panel value="symbols" pt="md"><SymbolsTab versionId={versionId} /></Tabs.Panel>
              <Tabs.Panel value="entry-points" pt="md"><EntryPointsTab versionId={versionId} /></Tabs.Panel>
              <Tabs.Panel value="inputs" pt="md"><InputsTab versionId={versionId} /></Tabs.Panel>
              <Tabs.Panel value="calls" pt="md"><CallsTab versionId={versionId} /></Tabs.Panel>
            </Tabs>
          )}
        </QueryState>
      )}
    </Stack>
  );
}
