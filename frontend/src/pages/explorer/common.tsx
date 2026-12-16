import { Anchor, Badge, Code, Table, Text, Tooltip } from '@mantine/core';
import { Link } from 'react-router-dom';
import type { CallSite, CallTarget, Registration } from '../../api/types';

const TARGET_COLORS: Record<CallTarget, string> = {
  project: 'blue',
  internal: 'gray',
  external: 'grape',
  unknown: 'orange',
};

export function TargetBadge({ target }: { target: CallTarget }) {
  return (
    <Badge size="xs" variant="light" color={TARGET_COLORS[target]}>
      {target}
    </Badge>
  );
}

/** Inferred relationships always show how they were resolved and how sure we are. */
export function Confidence({ value, resolution }: { value: number; resolution: string | null }) {
  const color = value >= 0.9 ? 'green' : value >= 0.5 ? 'yellow' : value > 0 ? 'orange' : 'gray';
  return (
    <Tooltip label={`resolution: ${resolution ?? 'n/a'}`}>
      <Badge size="xs" variant="outline" color={color}>
        {value.toFixed(1)} {resolution}
      </Badge>
    </Tooltip>
  );
}

export function FileLink({ versionId, fileId, path, line }: { versionId: string; fileId: string; path: string | null; line?: number | null }) {
  return (
    <Anchor component={Link} to={`/explorer/${versionId}/files/${fileId}${line ? `?line=${line}` : ''}`} size="sm">
      {path ?? fileId}
      {line ? `:${line}` : ''}
    </Anchor>
  );
}

export function FnLink({ versionId, id, label }: { versionId: string; id: string | null; label: string | null }) {
  if (!id) return <Text size="sm">{label ?? '(file scope)'}</Text>;
  return (
    <Anchor component={Link} to={`/explorer/${versionId}/functions/${id}`} size="sm" ff="monospace">
      {label ?? id}
    </Anchor>
  );
}

export function CallTable({ versionId, calls, side }: { versionId: string; calls: CallSite[]; side: 'caller' | 'callee' }) {
  if (calls.length === 0) return <Text c="dimmed" size="sm">None.</Text>;
  return (
    <Table striped fz="sm" verticalSpacing={4}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>{side === 'caller' ? 'Caller' : 'Callee'}</Table.Th>
          <Table.Th>Kind</Table.Th>
          <Table.Th>Target</Table.Th>
          <Table.Th>Resolution</Table.Th>
          <Table.Th>Location</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {calls.map((c) => (
          <Table.Tr key={c.id}>
            <Table.Td>
              {side === 'caller' ? (
                <FnLink versionId={versionId} id={c.caller_function_id} label={c.caller_fqn} />
              ) : (
                <FnLink
                  versionId={versionId}
                  id={c.callee_function_id}
                  label={c.callee_fqn ?? `${c.receiver ? `${c.receiver}->` : ''}${c.callee_name ?? '<dynamic>'}`}
                />
              )}
              {c.candidate_count && c.candidate_count > 1 ? (
                <Text span size="xs" c="dimmed"> ({c.candidate_count} candidates)</Text>
              ) : null}
            </Table.Td>
            <Table.Td>{c.call_kind}</Table.Td>
            <Table.Td><TargetBadge target={c.target} /></Table.Td>
            <Table.Td><Confidence value={c.confidence} resolution={c.resolution} /></Table.Td>
            <Table.Td><FileLink versionId={versionId} fileId={c.file_id} path={c.file_path} line={c.line} /></Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function regDetails(r: Registration): string {
  const d = r.details ?? {};
  const parts: string[] = [];
  if (r.kind === 'rest_route') {
    parts.push(d.permission_callback_present ? `permission_callback: ${String(d.permission_callback)}` : 'no permission_callback');
  }
  if (d.capability) parts.push(`capability: ${String(d.capability)}`);
  if (d.priority !== undefined) parts.push(`priority ${String(d.priority)}`);
  if (Array.isArray(d.is_granted)) parts.push(`IsGranted`);
  if (d.via) parts.push(`via ${String(d.via)}`);
  return parts.join(' · ');
}

export function RegistrationTable({ versionId, regs }: { versionId: string; regs: Registration[] }) {
  if (regs.length === 0) return <Text c="dimmed" size="sm">None.</Text>;
  return (
    <Table striped fz="sm" verticalSpacing={4}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Framework</Table.Th>
          <Table.Th>Kind</Table.Th>
          <Table.Th>Name / route</Table.Th>
          <Table.Th>Callback</Table.Th>
          <Table.Th title="Security-relevant arguments, exactly as written in the code">Guards as written</Table.Th>
          <Table.Th>Registered at</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {regs.map((r) => (
          <Table.Tr key={r.id}>
            <Table.Td>{r.framework}</Table.Td>
            <Table.Td>
              <Text size="xs" fw={600} c={r.kind.includes('nopriv') ? 'red' : 'blue'} style={{ whiteSpace: 'nowrap' }}>
                {r.kind}
              </Text>
            </Table.Td>
            <Table.Td>
              {r.http_methods && <Text span size="xs" c="dimmed">{r.http_methods.join(',')} </Text>}
              {r.name ? <Code>{r.name}</Code> : <Text span size="xs" c="dimmed">(computed at runtime)</Text>}
            </Table.Td>
            <Table.Td>
              {r.callback_function_id || r.callback ? (
                <FnLink versionId={versionId} id={r.callback_function_id} label={r.callback} />
              ) : (
                <Text span size="xs" c="dimmed">(dynamic callable)</Text>
              )}
              {r.callback_resolution && !r.callback_function_id && r.callback && (
                <Text span size="xs" c="dimmed"> ({r.callback_resolution})</Text>
              )}
            </Table.Td>
            <Table.Td><Text size="xs">{regDetails(r)}</Text></Table.Td>
            <Table.Td><FileLink versionId={versionId} fileId={r.file_id} path={r.file_path} line={r.line} /></Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}
