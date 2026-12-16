import { Anchor, Badge, Button, Card, Code, Group, Stack, Table, Text, Title } from '@mantine/core';
import { useMutation, useQueryClient, useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api/client';
import type { RepositoryVersion } from '../api/types';
import { QueryState } from '../components/QueryState';
import { formatBytes, formatDate, shortSha } from '../components/format';
import { JobsTable } from './Jobs';

function IndexControls({ v }: { v: RepositoryVersion }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const start = useMutation({
    mutationFn: () => api.startIndex(v.id),
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ['versions', v.repository_id] });
      navigate(`/jobs/${job.id}`);
    },
  });
  const idx = v.source_index;
  const color = idx?.status === 'ready' ? 'green' : idx?.status === 'failed' ? 'red' : 'blue';
  return (
    <Group gap="xs">
      <Text size="sm">Source index:</Text>
      {idx ? <Badge color={color} variant="light">{idx.status}</Badge> : <Badge color="gray" variant="outline">not indexed</Badge>}
      {idx?.status === 'ready' && (
        <Button component={Link} to={`/explorer/${v.id}`} size="xs" variant="light">
          Explore code
        </Button>
      )}
      {v.status === 'ready' && idx?.status !== 'running' && (
        <Button size="xs" variant="subtle" loading={start.isPending} onClick={() => start.mutate()}>
          {idx ? 'Rebuild index' : 'Build index'}
        </Button>
      )}
      {start.error && <Text size="xs" c="red">{(start.error as Error).message}</Text>}
    </Group>
  );
}

function VersionCard({ v }: { v: RepositoryVersion }) {
  const langs = Object.entries(v.language_stats ?? {}).sort((a, b) => b[1].bytes - a[1].bytes);
  return (
    <Card withBorder>
      <Stack gap={6}>
        <Group justify="space-between">
          <Group gap="xs">
            <Code>{v.commit_sha}</Code>
            <Badge variant="light">{v.ref_type}</Badge>
            {v.requested_ref && <Badge variant="outline">{v.requested_ref}</Badge>}
            {v.release_version && <Badge color="grape">{v.release_version}</Badge>}
          </Group>
          <Badge color={v.status === 'ready' ? 'green' : 'gray'}>{v.status}</Badge>
        </Group>
        <Text size="sm">
          {v.commit_subject} <Text span c="dimmed">— {v.commit_author}, {formatDate(v.commit_date)}</Text>
        </Text>
        <IndexControls v={v} />
        <Table withRowBorders={false} verticalSpacing={2}>
          <Table.Tbody>
            <Table.Tr><Table.Td w={200}>Files</Table.Td><Table.Td>{v.file_count} ({v.php_file_count} PHP), {formatBytes(v.size_bytes)}</Table.Td></Table.Tr>
            <Table.Tr><Table.Td>Primary language</Table.Td><Table.Td>{v.primary_language ?? '—'}</Table.Td></Table.Tr>
            <Table.Tr><Table.Td>Framework (hint)</Table.Td><Table.Td>{v.framework ?? 'none detected'}</Table.Td></Table.Tr>
            <Table.Tr><Table.Td>PHP requirement</Table.Td><Table.Td>{v.php_version_constraint ?? '—'}</Table.Td></Table.Tr>
            <Table.Tr><Table.Td>License</Table.Td><Table.Td>{v.license ?? '—'}</Table.Td></Table.Tr>
            <Table.Tr><Table.Td>Composer package</Table.Td><Table.Td>{(v.composer_metadata?.name as string) ?? '—'}</Table.Td></Table.Tr>
            <Table.Tr><Table.Td>Snapshot</Table.Td><Table.Td><Code>{v.storage_path}</Code></Table.Td></Table.Tr>
            <Table.Tr><Table.Td>Tree SHA</Table.Td><Table.Td><Code>{shortSha(v.tree_sha)}</Code></Table.Td></Table.Tr>
          </Table.Tbody>
        </Table>
        {v.framework_evidence && v.framework_evidence.length > 0 && (
          <Text size="xs" c="dimmed">
            Framework evidence:{' '}
            {v.framework_evidence.map((e) => `${e.framework} (${e.source}: ${e.reason})`).join('; ')}
          </Text>
        )}
        {langs.length > 0 && (
          <Group gap={4}>
            {langs.map(([lang, s]) => (
              <Badge key={lang} size="sm" variant="dot">
                {lang} {s.files}
              </Badge>
            ))}
          </Group>
        )}
      </Stack>
    </Card>
  );
}

export function RepositoryDetail() {
  const { repositoryId = '' } = useParams();
  const repo = useQuery({ queryKey: ['repository', repositoryId], queryFn: () => api.getRepository(repositoryId) });
  const versions = useQuery({
    queryKey: ['versions', repositoryId],
    queryFn: () => api.listVersions(repositoryId),
    refetchInterval: 5_000,
  });
  const jobs = useQuery({
    queryKey: ['jobs', 'repo', repositoryId],
    queryFn: () => api.listJobs({ repositoryId }),
    refetchInterval: 3_000,
  });
  return (
    <QueryState isLoading={repo.isLoading} error={repo.error}>
      <Stack>
        <Title order={2}>
          {repo.data?.owner}/{repo.data?.name}
        </Title>
        <Text size="sm">
          <Anchor href={repo.data?.canonical_url} target="_blank" rel="noreferrer">
            {repo.data?.canonical_url}
          </Anchor>{' '}
          · project{' '}
          <Anchor component={Link} to={`/projects/${repo.data?.project_id}`}>
            open
          </Anchor>
        </Text>
        <Title order={4}>Ingested versions</Title>
        <QueryState isLoading={versions.isLoading} error={versions.error}>
          {versions.data?.length === 0 && <Text c="dimmed">No versions ingested yet.</Text>}
          {versions.data?.map((v) => <VersionCard key={v.id} v={v} />)}
        </QueryState>
        <Title order={4}>Jobs</Title>
        <QueryState isLoading={jobs.isLoading} error={jobs.error}>
          <JobsTable jobs={jobs.data?.items ?? []} />
        </QueryState>
      </Stack>
    </QueryState>
  );
}
