import { Anchor, Button, Card, Group, Stack, Table, Text, TextInput, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api/client';
import type { Repository } from '../api/types';
import { QueryState } from '../components/QueryState';
import { formatDate } from '../components/format';

function IngestForm({ repo }: { repo: Repository }) {
  const [ref, setRef] = useState('');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const ingest = useMutation({
    mutationFn: () => api.ingest(repo.id, ref.trim() || null),
    onSuccess: (job) => {
      void qc.invalidateQueries({ queryKey: ['jobs'] });
      navigate(`/jobs/${job.id}`);
    },
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        ingest.mutate();
      }}
    >
      <Group gap="xs" wrap="nowrap" align="flex-start">
        <TextInput
          size="xs"
          placeholder="commit SHA, tag or branch (blank = HEAD)"
          aria-label={`Ref to ingest for ${repo.name}`}
          value={ref}
          onChange={(e) => setRef(e.currentTarget.value)}
          error={ingest.error?.message}
          w={300}
        />
        <Button size="xs" type="submit" loading={ingest.isPending}>
          Ingest
        </Button>
      </Group>
    </form>
  );
}

export function ProjectDetail() {
  const { projectId = '' } = useParams();
  const qc = useQueryClient();
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.getProject(projectId) });
  const repos = useQuery({
    queryKey: ['repositories', projectId],
    queryFn: () => api.listRepositories(projectId),
  });
  const [url, setUrl] = useState('');
  const register = useMutation({
    mutationFn: () => api.createRepository(projectId, url.trim()),
    onSuccess: () => {
      setUrl('');
      void qc.invalidateQueries({ queryKey: ['repositories', projectId] });
      void qc.invalidateQueries({ queryKey: ['stats'] });
    },
  });

  return (
    <QueryState isLoading={project.isLoading} error={project.error}>
      <Stack>
        <Title order={2}>{project.data?.name}</Title>
        {project.data?.description && <Text c="dimmed">{project.data.description}</Text>}
        <Card withBorder>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (url.trim()) register.mutate();
            }}
          >
            <Stack gap="xs">
              <Text fw={600}>Register a public repository</Text>
              <Text size="xs" c="dimmed">
                Public HTTPS URLs on allow-listed hosts only (by default github.com, gitlab.com,
                bitbucket.org, codeberg.org).
              </Text>
              <Group align="flex-start">
                <TextInput
                  aria-label="Repository URL"
                  placeholder="https://github.com/owner/name"
                  value={url}
                  onChange={(e) => setUrl(e.currentTarget.value)}
                  error={register.error?.message}
                  style={{ flex: 1 }}
                />
                <Button type="submit" loading={register.isPending} disabled={!url.trim()}>
                  Register
                </Button>
              </Group>
            </Stack>
          </form>
        </Card>
        <QueryState isLoading={repos.isLoading} error={repos.error}>
          {repos.data?.items.length === 0 ? (
            <Text c="dimmed">No repositories registered.</Text>
          ) : (
            <Table.ScrollContainer minWidth={800}>
              <Table striped>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Repository</Table.Th>
                    <Table.Th>Language</Table.Th>
                    <Table.Th>Framework</Table.Th>
                    <Table.Th>Last ingested</Table.Th>
                    <Table.Th>Ingest</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {repos.data?.items.map((r) => (
                    <Table.Tr key={r.id}>
                      <Table.Td>
                        <Anchor component={Link} to={`/repositories/${r.id}`}>
                          {r.owner ? `${r.owner}/${r.name}` : r.name}
                        </Anchor>
                        <Text size="xs" c="dimmed">
                          {r.canonical_url}
                        </Text>
                      </Table.Td>
                      <Table.Td>{r.primary_language ?? '—'}</Table.Td>
                      <Table.Td>{r.framework ?? '—'}</Table.Td>
                      <Table.Td>{r.last_ingested_at ? formatDate(r.last_ingested_at) : 'never'}</Table.Td>
                      <Table.Td>
                        <IngestForm repo={r} />
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
          )}
        </QueryState>
      </Stack>
    </QueryState>
  );
}
