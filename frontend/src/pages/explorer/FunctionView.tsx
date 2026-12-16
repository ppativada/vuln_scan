import { Anchor, Badge, Card, Code, Group, NumberInput, SegmentedControl, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../../api/client';
import { QueryState } from '../../components/QueryState';
import { CallTable, FileLink, FnLink, RegistrationTable } from './common';
import { signature } from './signature';

function ReachabilityPanel({ versionId, functionId }: { versionId: string; functionId: string }) {
  const [direction, setDirection] = useState<'callees' | 'callers'>('callees');
  const [depth, setDepth] = useState<number>(3);
  const [minConf, setMinConf] = useState('0.5');
  const r = useQuery({
    queryKey: ['reach', functionId, direction, depth, minConf],
    queryFn: () => api.reachability(functionId, { direction, depth, min_confidence: minConf }),
  });
  const nodes = (r.data?.nodes ?? []).filter((n) => n.depth > 0).sort((a, b) => a.depth - b.depth || a.label.localeCompare(b.label));
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Group>
          <Text fw={600}>Reachability</Text>
          <SegmentedControl size="xs" value={direction} onChange={(v) => setDirection(v as 'callees' | 'callers')}
            data={[{ value: 'callees', label: 'What it may reach' }, { value: 'callers', label: 'Who may reach it' }]} />
          <NumberInput size="xs" w={90} min={1} max={10} value={depth} onChange={(v) => setDepth(Number(v) || 1)} prefix="depth " />
          <SegmentedControl size="xs" value={minConf} onChange={setMinConf}
            data={[{ value: '0', label: 'all edges' }, { value: '0.5', label: 'conf ≥ 0.5' }, { value: '0.9', label: 'conf ≥ 0.9' }]} />
        </Group>
        <Text size="xs" c="dimmed">
          Call-graph walk over syntactic call relationships. Reaching a function is not data flow: taint
          tracking arrives in Milestone 3.
        </Text>
        <QueryState isLoading={r.isLoading} error={r.error}>
          {r.data?.truncated && <Badge color="yellow" variant="light">depth or node limit reached</Badge>}
          {direction === 'callers' && (
            <>
              <Text size="sm" fw={600}>Entry points that reach this function</Text>
              <RegistrationTable versionId={versionId} regs={r.data?.entry_points ?? []} />
            </>
          )}
          <Table fz="sm" striped>
            <Table.Thead>
              <Table.Tr><Table.Th w={60}>Depth</Table.Th><Table.Th>{direction === 'callees' ? 'Reached' : 'Caller'}</Table.Th><Table.Th>Kind</Table.Th><Table.Th>Location</Table.Th></Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {nodes.map((n) => (
                <Table.Tr key={n.id}>
                  <Table.Td>{n.depth}</Table.Td>
                  <Table.Td><FnLink versionId={versionId} id={n.function_id} label={n.label} /></Table.Td>
                  <Table.Td><Badge size="xs" variant="light" color={n.kind === 'internal' ? 'gray' : n.kind === 'external' ? 'grape' : n.kind === 'unknown' ? 'orange' : 'blue'}>{n.kind}</Badge></Table.Td>
                  <Table.Td><Text size="xs" c="dimmed">{n.file_path ? `${n.file_path}:${n.line ?? ''}` : ''}</Text></Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </QueryState>
      </Stack>
    </Card>
  );
}

export function FunctionView() {
  const { versionId = '', functionId = '' } = useParams();
  const q = useQuery({ queryKey: ['function', functionId], queryFn: () => api.getFunction(functionId) });
  const d = q.data;
  const f = d?.function;
  return (
    <QueryState isLoading={q.isLoading} error={q.error}>
      {d && f && (
        <Stack>
          <Anchor component={Link} to={`/explorer/${versionId}?tab=symbols`} size="sm">← functions</Anchor>
          <Title order={3} ff="monospace" style={{ wordBreak: 'break-all' }}>{signature(f)}</Title>
          <Group gap="xs">
            <Badge variant="light">{f.kind}</Badge>
            {f.visibility && <Badge variant="outline">{f.visibility}</Badge>}
            {f.is_static && <Badge variant="outline">static</Badge>}
            {f.superglobal_reads > 0 && <Badge color="orange" variant="light">reads request input ×{f.superglobal_reads}</Badge>}
            <FileLink versionId={versionId} fileId={f.file_id} path={f.file_path} line={f.start_line} />
            {f.parent_function_id && <FnLink versionId={versionId} id={f.parent_function_id} label="(enclosing function)" />}
          </Group>
          {f.metrics && (
            <Text size="xs" c="dimmed">
              Lines {f.start_line}–{f.end_line} · {Object.entries(f.metrics).filter(([, v]) => v > 0).map(([k, v]) => `${k} ${v}`).join(' · ') || 'no branches'}
            </Text>
          )}
          {(d.attributes?.length || d.annotations?.length) ? (
            <Text size="sm">
              {d.attributes?.map((a) => <Code key={a.name} mr={4}>#[{a.name}]</Code>)}
              {d.annotations?.map((a, i) => <Code key={i} mr={4}>@{a.name}{a.text}</Code>)}
            </Text>
          ) : null}
          <Title order={5}>Framework entry points with this callback</Title>
          <RegistrationTable versionId={versionId} regs={d.entry_points} />
          {d.registered_here.length > 0 && (
            <>
              <Title order={5}>Registrations made inside this function</Title>
              <RegistrationTable versionId={versionId} regs={d.registered_here} />
            </>
          )}
          <Title order={5}>Request input and globals</Title>
          {d.globals.length === 0 ? <Text size="sm" c="dimmed">None read directly.</Text> : (
            <Group gap={6}>
              {d.globals.map((g) => (
                <Code key={g.id}>L{g.line} {g.kind === 'global' ? 'global ' : ''}{g.name}{g.key !== null ? `['${g.key}']` : ''}</Code>
              ))}
            </Group>
          )}
          <ReachabilityPanel versionId={versionId} functionId={functionId} />
          <Title order={5}>Callers ({d.callers.length})</Title>
          <CallTable versionId={versionId} calls={d.callers} side="caller" />
          <Title order={5}>Calls made ({d.callees.length})</Title>
          <CallTable versionId={versionId} calls={d.callees} side="callee" />
          {d.closures.length > 0 && (
            <>
              <Title order={5}>Closures defined inside</Title>
              {d.closures.map((c) => <FnLink key={c.id} versionId={versionId} id={c.id} label={c.fqn} />)}
            </>
          )}
        </Stack>
      )}
    </QueryState>
  );
}
