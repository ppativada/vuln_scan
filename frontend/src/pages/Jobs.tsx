import { Anchor, Group, Progress, SegmentedControl, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, isActive } from '../api/client';
import type { Job, JobStatus } from '../api/types';
import { QueryState } from '../components/QueryState';
import { StatusBadge } from '../components/StatusBadge';
import { duration, formatDate, shortSha } from '../components/format';

const displayRef = (ref: string | null) =>
  ref == null ? 'HEAD' : /^[0-9a-f]{40}$/.test(ref) ? shortSha(ref) : ref;

export function JobsTable({ jobs }: { jobs: Job[] }) {
  if (jobs.length === 0) return <Text c="dimmed">No jobs.</Text>;
  return (
    <Table.ScrollContainer minWidth={700}>
      <Table striped highlightOnHover>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Job</Table.Th>
            <Table.Th w={120}>Status</Table.Th>
            <Table.Th w={220}>Progress</Table.Th>
            <Table.Th>Ref → commit</Table.Th>
            <Table.Th>Created</Table.Th>
            <Table.Th>Duration</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {jobs.map((j) => (
            <Table.Tr key={j.id}>
              <Table.Td>
                <Anchor component={Link} to={`/jobs/${j.id}`} size="sm">
                  {j.job_type} · {j.id.slice(0, 8)}
                </Anchor>
              </Table.Td>
              <Table.Td>
                <StatusBadge status={j.status} />
              </Table.Td>
              <Table.Td>
                <Group gap="xs" wrap="nowrap">
                  <Progress value={j.progress} w={120} animated={isActive(j.status)} />
                  <Text size="xs">{j.current_stage ?? `${j.progress}%`}</Text>
                </Group>
              </Table.Td>
              <Table.Td>
                <Text size="xs">
                  {displayRef(j.parameters.ref as string | null)}
                  {j.result?.commit_sha ? ` → ${shortSha(j.result.commit_sha as string)}` : ''}
                </Text>
              </Table.Td>
              <Table.Td>
                <Text size="xs">{formatDate(j.created_at)}</Text>
              </Table.Td>
              <Table.Td>
                <Text size="xs">{duration(j.started_at, j.finished_at)}</Text>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

export function Jobs() {
  const [filter, setFilter] = useState<'all' | JobStatus>('all');
  const jobs = useQuery({
    queryKey: ['jobs', filter],
    queryFn: () => api.listJobs(filter === 'all' ? {} : { status: filter }),
    refetchInterval: 2_000,
  });
  return (
    <Stack>
      <Title order={2}>Analysis Jobs</Title>
      <SegmentedControl
        value={filter}
        onChange={(v) => setFilter(v as typeof filter)}
        data={['all', 'queued', 'running', 'succeeded', 'failed', 'cancelled']}
        w="fit-content"
      />
      <QueryState isLoading={jobs.isLoading} error={jobs.error}>
        <Text size="sm" c="dimmed">
          {jobs.data?.total ?? 0} job(s)
        </Text>
        <JobsTable jobs={jobs.data?.items ?? []} />
      </QueryState>
    </Stack>
  );
}
