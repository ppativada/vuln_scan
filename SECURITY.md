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

## Known gaps (tracked in IMPLEMENTATION_STATUS.md)

* The API has no authentication or authorisation yet. Keep it on localhost.
* The ingestion worker shares a network with the database. Later milestones run any code
  execution (PHP parsing of untrusted files, dynamic tests) in separate network-isolated
  sandboxes, never in the API/worker containers.
* Total disk usage across repositories isn't capped yet (only per repository).

## Reporting a problem in Argus itself

Open a private issue with the maintainer. Don't include third-party vulnerability details in
public issues.
