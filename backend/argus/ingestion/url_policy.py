"""Validation and canonicalisation of repository source URLs.

Only public HTTPS git hosts on an allow-list are accepted by default. This keeps the
ingestion worker from being pointed at internal services (SSRF), at local files, or at
transports such as ``ext::`` / ``ssh://`` that can run commands or need credentials.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from argus.ingestion.errors import SourcePolicyError

_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


@dataclass(frozen=True)
class SourceLocation:
    url: str
    """URL handed to git."""
    canonical_url: str
    """Normalised identity used for duplicate detection."""
    host: str | None
    owner: str | None
    name: str
    is_local: bool = False


def parse_source(raw: str, allowed_hosts: list[str], allow_local: bool = False) -> SourceLocation:
    raw = raw.strip()
    if not raw:
        raise SourcePolicyError("Repository URL is empty")
    if len(raw) > 2048:
        raise SourcePolicyError("Repository URL is too long")
    if any(ord(c) < 0x21 for c in raw):
        raise SourcePolicyError("Repository URL contains whitespace or control characters")

    if raw.startswith("file://") or raw.startswith("/"):
        if not allow_local:
            raise SourcePolicyError("Local repository sources are disabled")
        path = Path(raw.removeprefix("file://")).resolve()
        if not path.exists():
            raise SourcePolicyError(f"Local repository path does not exist: {path}")
        name = path.name.removesuffix(".git") or "repository"
        return SourceLocation(
            url=f"file://{path}",
            canonical_url=f"file://{path}",
            host=None,
            owner=None,
            name=name,
            is_local=True,
        )

    parts = urlsplit(raw)
    if parts.scheme.lower() != "https":
        raise SourcePolicyError("Only https:// repository URLs are accepted")
    if parts.username or parts.password:
        raise SourcePolicyError("Credentials in repository URLs are not accepted")
    if parts.port is not None:
        raise SourcePolicyError("Custom ports are not accepted in repository URLs")
    if parts.query or parts.fragment:
        raise SourcePolicyError("Query strings and fragments are not accepted")

    host = (parts.hostname or "").lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        raise SourcePolicyError("IP-address hosts are not accepted")
    except ValueError:
        pass
    allowed = {h.lower() for h in allowed_hosts}
    if host not in allowed:
        raise SourcePolicyError(
            f"Host '{host}' is not on the allow-list ({', '.join(sorted(allowed))})"
        )

    segments = [s for s in parts.path.split("/") if s]
    if segments and segments[-1].endswith(".git"):
        segments[-1] = segments[-1][: -len(".git")]
    if len(segments) < 2:
        raise SourcePolicyError("Repository URL must look like https://host/owner/name")
    # GitLab allows nested groups; GitHub/Bitbucket/Codeberg use exactly owner/name.
    if host != "gitlab.com" and len(segments) != 2:
        raise SourcePolicyError("Repository URL must look like https://host/owner/name")
    if len(segments) > 6 or not all(_SEGMENT.match(s) for s in segments):
        raise SourcePolicyError("Repository path contains unsupported characters")
    if any(s in {".", ".."} or s.endswith(".") for s in segments):
        raise SourcePolicyError("Repository path contains unsupported segments")

    owner = "/".join(segments[:-1])
    name = segments[-1]
    canonical = f"https://{host}/{owner.lower()}/{name.lower()}"
    return SourceLocation(
        url=f"https://{host}/{owner}/{name}.git",
        canonical_url=canonical,
        host=host,
        owner=owner,
        name=name,
    )


_SHA40 = re.compile(r"^[0-9a-f]{40}$")
_REF = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)(?!.*@\{)[A-Za-z0-9._/+-]{1,200}(?<![./])$")


def is_full_sha(ref: str) -> bool:
    return bool(_SHA40.match(ref))


def validate_ref(ref: str | None) -> str | None:
    """Accept a full commit SHA, a tag, or a branch name. Rejects option-like input."""
    if ref is None:
        return None
    ref = ref.strip()
    if not ref:
        return None
    if is_full_sha(ref.lower()):
        return ref.lower()
    if not _REF.match(ref) or ref.endswith(".lock"):
        raise SourcePolicyError(f"Invalid git ref: {ref!r}")
    return ref
