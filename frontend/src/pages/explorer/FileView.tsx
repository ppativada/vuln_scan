import { Alert, Anchor, Badge, Box, Card, Code, Grid, Group, ScrollArea, Stack, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import { QueryState } from '../../components/QueryState';
import { FileLink, FnLink, RegistrationTable } from './common';

function Source({ fileId, line }: { fileId: string; line: number | null }) {
  const content = useQuery({ queryKey: ['content', fileId], queryFn: () => api.getFileContent(fileId) });
  const target = useRef<HTMLDivElement>(null);
  useEffect(() => {
    target.current?.scrollIntoView?.({ block: 'center' });
  }, [content.data, line]);
  const lines = content.data?.text.split('\n') ?? [];
  return (
    <QueryState isLoading={content.isLoading} error={content.error}>
      {content.data?.truncated && <Alert color="yellow">File is larger than 2 MB; showing the beginning only.</Alert>}
      <ScrollArea h="75vh" type="auto">
        <Box component="pre" ff="monospace" fz={12} m={0} style={{ lineHeight: 1.45 }}>
          {lines.map((text, i) => {
            const n = i + 1;
            const hit = n === line;
            return (
              <div key={n} id={`L${n}`} ref={hit ? target : undefined} style={{ background: hit ? 'var(--mantine-color-yellow-1)' : undefined, display: 'flex' }}>
                <span style={{ width: 52, flexShrink: 0, textAlign: 'right', paddingRight: 10, color: 'var(--mantine-color-dimmed)', userSelect: 'none' }}>{n}</span>
                {/* Rendered as text, never as HTML: the snapshot is untrusted content. */}
                <span style={{ whiteSpace: 'pre' }}>{text}</span>
              </div>
            );
          })}
        </Box>
      </ScrollArea>
    </QueryState>
  );
}

export function FileView() {
  const { versionId = '', fileId = '' } = useParams();
  const [params] = useSearchParams();
  const line = params.get('line') ? Number(params.get('line')) : null;
  const detail = useQuery({ queryKey: ['file', fileId], queryFn: () => api.getFile(fileId) });
  const d = detail.data;
  return (
    <QueryState isLoading={detail.isLoading} error={detail.error}>
      {d && (
        <Stack>
          <Group gap="xs">
            <Anchor component={Link} to={`/explorer/${versionId}?tab=files`} size="sm">← files</Anchor>
            <Title order={3} ff="monospace">{d.file.path}</Title>
            <Badge variant="light" color={d.file.parse_status === 'ok' ? 'green' : 'yellow'}>{d.file.parse_status}</Badge>
            {d.file.is_vendor && <Badge variant="outline">vendor</Badge>}
          </Group>
          <Text size="xs" c="dimmed">sha256 {d.file.sha256} · {d.file.line_count} lines</Text>
          {d.file.parse_errors?.map((e, i) => (
            <Alert key={i} color="yellow" p="xs">Line {e.line ?? '?'}: {e.message}</Alert>
          ))}
          <Grid>
            <Grid.Col span={{ base: 12, lg: 8 }}>
              <Card withBorder padding={0}><Source fileId={fileId} line={line} /></Card>
            </Grid.Col>
            <Grid.Col span={{ base: 12, lg: 4 }}>
              <Stack gap="sm">
                <Card withBorder padding="sm">
                  <Text fw={600} size="sm">Declarations</Text>
                  {d.classes.map((c) => (
                    <Text key={c.id} size="sm">
                      <Badge size="xs" variant="light" mr={4}>{c.kind}</Badge>
                      <Anchor component={Link} to={`?line=${c.start_line}`} size="sm" ff="monospace">{c.fqn}</Anchor>
                    </Text>
                  ))}
                  {d.functions.map((f) => (
                    <Text key={f.id} size="sm" pl={f.class_id || f.parent_function_id ? 'md' : 0}>
                      <FnLink versionId={versionId} id={f.id} label={f.kind === 'method' ? `::${f.name}` : f.fqn} />{' '}
                      <Anchor component={Link} to={`?line=${f.start_line}`} size="xs" c="dimmed">L{f.start_line}</Anchor>
                    </Text>
                  ))}
                  {d.classes.length + d.functions.length === 0 && <Text size="sm" c="dimmed">None.</Text>}
                </Card>
                <Card withBorder padding="sm">
                  <Text fw={600} size="sm">Includes</Text>
                  {d.includes.length === 0 && <Text size="sm" c="dimmed">None.</Text>}
                  {d.includes.map((i) => (
                    <Text key={i.id} size="xs">
                      L{i.line} {i.kind} <Code>{i.template ?? '(dynamic)'}</Code> →{' '}
                      {i.resolved_file_id ? <FileLink versionId={versionId} fileId={i.resolved_file_id} path={i.resolved_path} /> : <Text span c="dimmed" size="xs">{i.resolution}</Text>}
                    </Text>
                  ))}
                  {d.included_by.length > 0 && <Text fw={600} size="sm" mt="xs">Included by</Text>}
                  {d.included_by.map((i) => (
                    <Text key={i.id} size="xs"><FileLink versionId={versionId} fileId={i.file_id} path={i.file_path} line={i.line} /></Text>
                  ))}
                </Card>
                <Card withBorder padding="sm">
                  <Text fw={600} size="sm">Inputs and globals</Text>
                  {d.globals.length === 0 && <Text size="sm" c="dimmed">None.</Text>}
                  {d.globals.map((g) => (
                    <Text key={g.id} size="xs">
                      <Anchor component={Link} to={`?line=${g.line}`} size="xs">L{g.line}</Anchor>{' '}
                      <Code>{g.kind === 'global' ? 'global ' : ''}{g.name}{g.key !== null ? `['${g.key}']` : ''}</Code>{' '}
                      <Text span c="dimmed" size="xs">{g.function_fqn ?? '(file scope)'}</Text>
                    </Text>
                  ))}
                </Card>
              </Stack>
            </Grid.Col>
          </Grid>
          <Title order={5}>Entry points registered in this file</Title>
          <RegistrationTable versionId={versionId} regs={d.registrations} />
        </Stack>
      )}
    </QueryState>
  );
}
