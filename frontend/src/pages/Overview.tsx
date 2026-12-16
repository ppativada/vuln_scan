import { Badge, Card, Group, SimpleGrid, Stack, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { QueryState } from '../components/QueryState';
import { JobsTable } from './Jobs';

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <Card withBorder padding="md">
      <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
        {label}
      </Text>
      <Text size="xl" fw={700}>
        {value}
      </Text>
    </Card>
  );
}

export function Overview() {
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 10_000 });
  const stats = useQuery({ queryKey: ['stats'], queryFn: api.stats, refetchInterval: 5_000 });
  const jobs = useQuery({ queryKey: ['jobs', 'recent'], queryFn: () => api.listJobs(), refetchInterval: 3_000 });

  const s = stats.data;
  const active = (s?.jobs_by_status.queued ?? 0) + (s?.jobs_by_status.running ?? 0);

  return (
    <Stack>
      <Title order={2}>Overview</Title>
      <QueryState isLoading={health.isLoading} error={health.error}>
        <Group gap="xs">
          <Text size="sm">System:</Text>
          {health.data?.components.map((c) => (
            <Badge key={c.name} color={c.ok ? 'green' : 'red'} variant="light" title={c.detail ?? ''}>
              {c.name} {c.ok ? 'ok' : 'down'}
            </Badge>
          ))}
        </Group>
      </QueryState>
      <QueryState isLoading={stats.isLoading} error={stats.error}>
        {s && (
          <SimpleGrid cols={{ base: 2, md: 6 }}>
            <Stat label="Projects" value={s.projects} />
            <Stat label="Repositories" value={s.repositories} />
            <Stat label="Ingested versions" value={s.repository_versions} />
            <Stat label="Indexed versions" value={s.indexed_versions} />
            <Stat label="Active jobs" value={active} />
            <Stat label="Failed jobs" value={s.jobs_by_status.failed ?? 0} />
          </SimpleGrid>
        )}
      </QueryState>
      <Title order={4}>Recent jobs</Title>
      <QueryState isLoading={jobs.isLoading} error={jobs.error}>
        <JobsTable jobs={jobs.data?.items.slice(0, 10) ?? []} />
      </QueryState>
    </Stack>
  );
}
