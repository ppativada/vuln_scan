import { Anchor, Badge, Code, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import { QueryState } from '../../components/QueryState';
import { formatDate, shortSha } from '../../components/format';

export function ExplorerHome() {
  const q = useQuery({ queryKey: ['indexes'], queryFn: api.listIndexes, refetchInterval: 5_000 });
  return (
    <Stack>
      <Title order={2}>Repository Explorer</Title>
      <Text size="sm" c="dimmed">
        Indexed repository versions. Index a version from its repository page (indexing also starts
        automatically after ingestion).
      </Text>
      <QueryState isLoading={q.isLoading} error={q.error}>
        {q.data?.items.length === 0 ? (
          <Text c="dimmed">No version has been indexed yet.</Text>
        ) : (
          <Table striped highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Repository</Table.Th>
                <Table.Th>Commit</Table.Th>
                <Table.Th>Status</Table.Th>
                <Table.Th>Framework</Table.Th>
                <Table.Th>Files</Table.Th>
                <Table.Th>Functions</Table.Th>
                <Table.Th>Indexed</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {q.data?.items.map((i) => {
                const fns = (i.stats?.functions ?? {}) as Record<string, number>;
                return (
                  <Table.Tr key={i.id}>
                    <Table.Td>
                      <Anchor component={Link} to={`/explorer/${i.repository_version_id}`}>
                        {i.repository_owner}/{i.repository_name}
                      </Anchor>
                    </Table.Td>
                    <Table.Td>
                      <Code>{shortSha(i.commit_sha)}</Code> {i.requested_ref && <Badge size="xs" variant="outline">{i.requested_ref}</Badge>}
                    </Table.Td>
                    <Table.Td>
                      <Badge color={i.status === 'ready' ? 'green' : i.status === 'failed' ? 'red' : 'blue'} variant="light">
                        {i.status}
                      </Badge>
                    </Table.Td>
                    <Table.Td>{i.primary_framework ?? '—'}</Table.Td>
                    <Table.Td>{String(i.stats?.files ?? '—')}</Table.Td>
                    <Table.Td>{i.stats ? (fns.function ?? 0) + (fns.method ?? 0) : '—'}</Table.Td>
                    <Table.Td>{formatDate(i.finished_at)}</Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        )}
      </QueryState>
    </Stack>
  );
}
