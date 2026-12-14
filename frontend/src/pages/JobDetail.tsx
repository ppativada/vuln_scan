import { Alert, Anchor, Button, Card, Code, Group, Progress, Stack, Text, Timeline, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { api, isActive } from '../api/client';
import type { StageStatus } from '../api/types';
import { QueryState } from '../components/QueryState';
import { StatusBadge } from '../components/StatusBadge';
import { duration, formatDate } from '../components/format';

const BULLET: Record<StageStatus, string> = {
  pending: '·',
  running: '…',
  succeeded: '✓',
  failed: '✕',
  skipped: '↷',
  cancelled: '■',
};

export function JobDetail() {
  const { jobId = '' } = useParams();
  const qc = useQueryClient();
  const job = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => api.getJob(jobId),
    refetchInterval: (q) => (q.state.data && !isActive(q.state.data.status) ? false : 1_000),
  });
  const cancel = useMutation({
    mutationFn: () => api.cancelJob(jobId),
    onSuccess: (data) => qc.setQueryData(['job', jobId], data),
  });
  const j = job.data;
  const lastDone = j ? j.stages.filter((s) => s.status !== 'pending').length - 1 : -1;

  return (
    <QueryState isLoading={job.isLoading} error={job.error}>
      {j && (
        <Stack>
          <Group justify="space-between">
            <Title order={2}>Job {j.id.slice(0, 8)}</Title>
            {isActive(j.status) && (
              <Button color="orange" variant="light" onClick={() => cancel.mutate()} loading={cancel.isPending} disabled={j.cancel_requested}>
                {j.cancel_requested ? 'Cancellation requested' : 'Stop job'}
              </Button>
            )}
          </Group>
          <Group>
            <StatusBadge status={j.status} />
            <Text size="sm">{j.job_type}</Text>
            <Text size="sm" c="dimmed">
              ref {(j.parameters.ref as string | null) ?? 'HEAD'} · created {formatDate(j.created_at)} ·{' '}
              {duration(j.started_at, j.finished_at)}
            </Text>
          </Group>
          <Progress value={j.progress} size="lg" animated={isActive(j.status)} />
          {j.error_message && (
            <Alert color="red" title="Job failed">
              {j.error_message}
            </Alert>
          )}
          {j.repository_id && (
            <Text size="sm">
              Repository:{' '}
              <Anchor component={Link} to={`/repositories/${j.repository_id}`}>
                open
              </Anchor>
            </Text>
          )}
          <Card withBorder>
            <Timeline active={lastDone} bulletSize={22}>
              {j.stages.map((s) => (
                <Timeline.Item
                  key={s.name}
                  bullet={BULLET[s.status]}
                  color={s.status === 'failed' ? 'red' : s.status === 'cancelled' ? 'orange' : undefined}
                  title={
                    <Group gap="xs">
                      <Text fw={600} size="sm">
                        {s.name}
                      </Text>
                      <StatusBadge status={s.status} />
                      <Text size="xs" c="dimmed">
                        {duration(s.started_at, s.finished_at)}
                      </Text>
                    </Group>
                  }
                >
                  {s.message && (
                    <Text size="sm" c="dimmed">
                      {s.message}
                    </Text>
                  )}
                </Timeline.Item>
              ))}
            </Timeline>
          </Card>
          {j.result && (
            <Card withBorder>
              <Text fw={600} size="sm" mb={4}>
                Result
              </Text>
              <Code block>{JSON.stringify(j.result, null, 2)}</Code>
            </Card>
          )}
        </Stack>
      )}
    </QueryState>
  );
}
