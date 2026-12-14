import { Alert, Stack, Title } from '@mantine/core';

export function NotImplemented({ title, milestone }: { title: string; milestone: number }) {
  return (
    <Stack>
      <Title order={2}>{title}</Title>
      <Alert color="gray" title={`Planned for Milestone ${milestone}`}>
        This page is not built yet. It will show real data from the backend once Milestone{' '}
        {milestone} is implemented. No sample or placeholder data is shown in the meantime.
      </Alert>
    </Stack>
  );
}
