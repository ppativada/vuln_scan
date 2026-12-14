"""Thin, hardened wrapper around the ``git`` CLI.

Safety properties (see SECURITY.md):
* git only ever *reads* repository content; nothing from the repository is executed.
* Allowed transports are pinned per call (``protocol.allow=never`` + explicit allow).
* Hooks are disabled (``core.hooksPath=/dev/null``); LFS/smudge filters are neutralised.
* Symlinks are checked out as plain files (``core.symlinks=false``) so a snapshot can
  never point outside its own directory.
* Submodules are never fetched.
* Every command has a timeout and never prompts for credentials.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from argus.ingestion.errors import GitCommandError, IngestionError
from argus.ingestion.url_policy import is_full_sha
from argus.models.enums import RefType

log = logging.getLogger(__name__)

_HARDENING = [
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.symlinks=false",
    "-c",
    "core.protectNTFS=true",
    "-c",
    "core.protectHFS=true",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "submodule.recurse=false",
    "-c",
    "filter.lfs.smudge=",
    "-c",
    "filter.lfs.process=",
    "-c",
    "filter.lfs.required=false",
    "-c",
    "advice.detachedHead=false",
    "-c",
    "protocol.allow=never",
    "-c",
    "protocol.https.allow=always",
]


@dataclass(frozen=True)
class ResolvedRef:
    commit_sha: str
    ref_type: RefType
    ref_name: str | None


@dataclass(frozen=True)
class CommitInfo:
    commit_sha: str
    tree_sha: str
    commit_date: datetime
    author: str
    subject: str


class GitClient:
    def __init__(self, timeout: int = 600, allow_local: bool = False) -> None:
        self.timeout = timeout
        self.allow_local = allow_local

    def _env(self) -> dict[str, str]:
        env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR"}
            or k.upper() in {"HTTPS_PROXY", "NO_PROXY"}
            or k in {"SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO", "CURL_CA_BUNDLE"}
        }
        env.update(
            GIT_TERMINAL_PROMPT="0",
            GIT_ASKPASS="/bin/false",
            SSH_ASKPASS="/bin/false",
            GIT_LFS_SKIP_SMUDGE="1",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_NO_REPLACE_OBJECTS="1",
        )
        return env

    def run(
        self, args: list[str], cwd: Path | None = None, extra_env: dict[str, str] | None = None
    ) -> str:
        cmd = ["git", *_HARDENING]
        if self.allow_local:
            cmd += ["-c", "protocol.file.allow=always"]
        cmd += args
        env = self._env()
        if extra_env:
            env.update(extra_env)
        log.debug("git command", extra={"argv": cmd[len(_HARDENING) + 1 :]})
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitCommandError(f"git {args[0]} timed out after {self.timeout}s") from exc
        if proc.returncode != 0:
            stderr = proc.stderr.strip().splitlines()
            tail = " | ".join(stderr[-3:]) if stderr else "no output"
            raise GitCommandError(f"git {args[0]} failed (exit {proc.returncode}): {tail}")
        return proc.stdout

    # ---- remote inspection -------------------------------------------------

    def resolve_ref(self, url: str, ref: str | None) -> ResolvedRef:
        """Resolve a branch/tag/HEAD to a commit with ``ls-remote`` (no download).

        A full 40-hex SHA is accepted as-is; it is verified when fetched.
        """
        if ref is not None and is_full_sha(ref):
            return ResolvedRef(commit_sha=ref, ref_type=RefType.COMMIT, ref_name=None)
        if ref is None:
            out = self.run(["ls-remote", "--", url, "HEAD"])
            line = next((ln for ln in out.splitlines() if ln.endswith("\tHEAD")), None)
            if not line:
                raise IngestionError("Remote has no HEAD; specify a branch, tag or commit")
            return ResolvedRef(
                commit_sha=line.split("\t")[0], ref_type=RefType.HEAD, ref_name="HEAD"
            )

        out = self.run(
            [
                "ls-remote",
                "--",
                url,
                f"refs/tags/{ref}",
                f"refs/tags/{ref}^{{}}",
                f"refs/heads/{ref}",
            ]
        )
        refs: dict[str, str] = {}
        for ln in out.splitlines():
            if "\t" in ln:
                sha, name = ln.split("\t", 1)
                refs[name] = sha
        # Annotated tags: the peeled ``^{}`` entry is the commit; lightweight tags have none.
        for name, rtype in (
            (f"refs/tags/{ref}^{{}}", RefType.TAG),
            (f"refs/tags/{ref}", RefType.TAG),
            (f"refs/heads/{ref}", RefType.BRANCH),
        ):
            if name in refs:
                return ResolvedRef(commit_sha=refs[name], ref_type=rtype, ref_name=ref)
        hint = (
            " (abbreviated commit SHAs are not supported; give all 40 hex characters)"
            if (all(c in "0123456789abcdef" for c in ref.lower()) and 7 <= len(ref) < 40)
            else ""
        )
        raise IngestionError(f"Ref {ref!r} was not found as a tag or branch on the remote{hint}")

    # ---- local cache -------------------------------------------------------

    def ensure_cache(self, cache_dir: Path, url: str) -> None:
        """Create (or re-point) a bare, objects-only cache repository for one source."""
        if not (cache_dir / "HEAD").exists():
            cache_dir.mkdir(parents=True, exist_ok=True)
            self.run(["init", "--bare", "--quiet", str(cache_dir)])
            self.run(["remote", "add", "origin", url], cwd=cache_dir)
            shutil.rmtree(cache_dir / "hooks", ignore_errors=True)
        else:
            self.run(["remote", "set-url", "origin", url], cwd=cache_dir)

    def has_commit(self, cache_dir: Path, sha: str) -> bool:
        try:
            out = self.run(["cat-file", "-t", sha], cwd=cache_dir)
        except GitCommandError:
            return False
        return out.strip() == "commit"

    def fetch_commit(self, cache_dir: Path, sha: str) -> None:
        """Fetch exactly one commit (shallow, no tags). Skips the network if cached."""
        if self.has_commit(cache_dir, sha):
            return
        self.run(
            [
                "fetch",
                "--quiet",
                "--depth=1",
                "--no-tags",
                "--no-recurse-submodules",
                "origin",
                sha,
            ],
            cwd=cache_dir,
        )
        if not self.has_commit(cache_dir, sha):
            raise IngestionError(f"Commit {sha} was not returned by the remote")

    def commit_info(self, cache_dir: Path, sha: str) -> CommitInfo:
        out = self.run(
            ["log", "-1", "--no-show-signature", "--format=%H%x00%T%x00%cI%x00%an%x00%s", sha],
            cwd=cache_dir,
        ).rstrip("\n")
        commit, tree, date, author, subject = out.split("\x00", 4)
        return CommitInfo(
            commit_sha=commit,
            tree_sha=tree,
            commit_date=datetime.fromisoformat(date),
            author=author[:255],
            subject=subject,
        )

    def export_tree(self, cache_dir: Path, sha: str, dest: Path) -> None:
        """Materialise the tree of ``sha`` at ``dest`` atomically (temp dir + rename)."""
        if dest.exists():
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".tmp-", dir=dest.parent))
        index = tmp.with_suffix(".index")
        try:
            self.run(
                [
                    "--git-dir",
                    str(cache_dir),
                    "--work-tree",
                    str(tmp),
                    "checkout",
                    "--force",
                    sha,
                    "--",
                    ".",
                ],
                extra_env={"GIT_INDEX_FILE": str(index)},
            )
            tmp.rename(dest)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        finally:
            index.unlink(missing_ok=True)


def directory_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                continue
    return total
