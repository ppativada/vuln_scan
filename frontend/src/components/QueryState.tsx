import { Alert, Center, Loader } from '@mantine/core';
import type { ReactNode } from 'react';

interface Props {
  isLoading: boolean;
  error: unknown;
  children: ReactNode;
}

/** Shows a spinner or the real API error; never substitutes placeholder data. */
export function QueryState({ isLoading, error, children }: Props) {
  if (isLoading)
    return (
      <Center p="xl">
        <Loader />
      </Center>
    );
  if (error)
    return (
      <Alert color="red" title="Could not load data from the Argus API">
        {error instanceof Error ? error.message : String(error)}
      </Alert>
    );
  return <>{children}</>;
}
