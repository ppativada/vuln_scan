# Security policy and safety model

## Research rules (non-negotiable)

1. Only public source code, intentionally vulnerable applications, or systems you are
   explicitly authorised to test.
2. No automated testing against public production systems.
3. Findings are never marked validated just because an AI model says so. Validation needs
   technical evidence and human review.
4. No external communication or publication (vendor contact, CVE request, advisories)
   without explicit human approval.

## Platform safety (implemented in Milestone 1)

Ingestion treats every repository as hostile input:

* **Source allow-list**: only `https://` URLs on configured public forges. Rejected: other
  schemes (`ssh`, `git`, `file`, `ext::`), credentials in URLs, custom ports, IP-literal hosts,
  unknown hosts, query strings. This prevents SSRF against internal services and git transports
  that run commands. The policy is re-checked when a job runs.
* **Ref validation**: refs are checked against a strict pattern, and option-like values
  (`--upload-pack=…`) are refused. `ls-remote` receives the URL after `--`, and fetches use only a validated 40-hex SHA.
* **Hardened git**: `protocol.allow=never` with only https enabled, hooks disabled
  (`core.hooksPath=/dev/null`, cache `hooks/` removed), LFS/smudge filters neutralised,
  submodules never fetched, no credential prompts, a minimal environment, timeouts on every
  command.
* **No execution**: snapshots are only read (os.walk without following links, size-capped
  reads, JSON parsing). Nothing from a repository is run, included or interpreted.
* **Symlink containment**: checkouts use `core.symlinks=false`, so links become plain text
  files and can't point outside the snapshot.
* **Resource limits**: per-repository cache size limit, git timeouts, Celery hard time limits.
* **Containers**: backend runs as non-root uid 10001 with `no-new-privileges` and all
  capabilities dropped. Ports bind to localhost only.
* **Secrets**: none in source. Configuration comes from `.env` (git-ignored).

## Parsing untrusted code (Milestone 2)

* The worker parses repository PHP with nikic/PHP-Parser in a separate `php` process. The
  extractor reads the file as text and builds an AST; it never `include`s, `eval`s or runs
  any of it. A test plants a file that would write `ARGUS_EXECUTED` if it ever ran and checks
  that it never appears (in pytest and in the Docker Compose check).
* The PHP process runs with `auto_prepend_file`/`auto_append_file` disabled, a memory limit
  (`ARGUS_PHP_EXTRACTOR_MEMORY_LIMIT`) and a wall-clock limit per batch. A batch that crashes
  or times out is retried file by file and the bad file is recorded as an error.
* Files over `ARGUS_INDEX_MAX_FILE_BYTES` are listed but not parsed; symlinks are never
  followed; the number of files per version is capped.
* Composer is never run on analysed repositories: `composer.json`/`composer.lock` are read
  as JSON only. Composer runs only at image build time, on Argus's own pinned manifest.
* The dashboard shows analysed source as text (never HTML), and the content endpoint serves
  `text/plain` with `nosniff` and a `default-src 'none'` CSP, only for paths inside the
  version's snapshot.

## Known gaps (tracked in IMPLEMENTATION_STATUS.md)

* The API has no authentication or authorisation yet. Keep it on localhost.
* The worker shares a network with the database. It parses untrusted PHP (Milestone 2) but
  does not execute it (see "Parsing untrusted code" below). Dynamic tests (Milestone 5) will
  run in separate network-isolated sandboxes, never in the API/worker containers.
* Total disk usage across repositories isn't capped yet (only per repository).

## Reporting a problem in Argus itself

Open a private issue with the maintainer. Don't include third-party vulnerability details in
public issues.
