import { Badge } from '@mantine/core';
import type { JobStatus, StageStatus } from '../api/types';

const COLORS: Record<JobStatus | StageStatus, string> = {
  queued: 'gray',
  pending: 'gray',
  running: 'blue',
  succeeded: 'green',
  failed: 'red',
  cancelled: 'orange',
  skipped: 'gray',
};

export function StatusBadge({ status }: { status: JobStatus | StageStatus }) {
  return (
    <Badge style={{ flexShrink: 0, overflow: 'visible' }} miw={90} color={COLORS[status]} variant={status === 'skipped' ? 'outline' : 'light'}>
      {status}
    </Badge>
  );
}
