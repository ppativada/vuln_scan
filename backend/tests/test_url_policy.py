import pytest

from argus.ingestion.errors import SourcePolicyError
from argus.ingestion.url_policy import parse_source, validate_ref

HOSTS = ["github.com", "gitlab.com"]


@pytest.mark.parametrize(
    ("url", "canonical", "owner", "name"),
    [
        (
            "https://github.com/WordPress/hello-dolly",
            "https://github.com/wordpress/hello-dolly",
            "WordPress",
            "hello-dolly",
        ),
        (
            "https://github.com/WordPress/hello-dolly.git",
            "https://github.com/wordpress/hello-dolly",
            "WordPress",
            "hello-dolly",
        ),
        (
            "https://GitHub.com/WordPress/hello-dolly/",
            "https://github.com/wordpress/hello-dolly",
            "WordPress",
            "hello-dolly",
        ),
        (
            "https://gitlab.com/group/sub/proj",
            "https://gitlab.com/group/sub/proj",
            "group/sub",
            "proj",
        ),
    ],
)
def test_accepts_and_canonicalises(url: str, canonical: str, owner: str, name: str) -> None:
    loc = parse_source(url, HOSTS)
    assert loc.canonical_url == canonical
    assert loc.owner == owner
    assert loc.name == name
    assert loc.url.startswith("https://") and loc.url.endswith(".git")


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",  # plain http
        "git@github.com:a/b.git",  # ssh shorthand
        "ssh://git@github.com/a/b",
        "ext::sh -c touch% /tmp/pwned",  # command-executing transport
        "https://user:pw@github.com/a/b",  # credentials
        "https://github.com:8443/a/b",  # custom port
        "https://127.0.0.1/a/b",  # IP literal
        "https://169.254.169.254/latest/meta-data",
        "https://internal.corp/a/b",  # not allow-listed
        "https://github.com.evil.com/a/b",
        "https://github.com/a",  # missing name
        "https://github.com/a/b/c",  # extra path on GitHub
        "https://github.com/a/b?x=1",
        "https://github.com/../b",
        "https://github.com/-a/b",
        "file:///etc",
        "/etc",
        "",
        "https://github.com/a/b c",
    ],
)
def test_rejects(url: str) -> None:
    with pytest.raises(SourcePolicyError):
        parse_source(url, HOSTS)


def test_local_sources_only_when_enabled(tmp_path) -> None:
    with pytest.raises(SourcePolicyError):
        parse_source(str(tmp_path), HOSTS, allow_local=False)
    loc = parse_source(str(tmp_path), HOSTS, allow_local=True)
    assert loc.is_local and loc.url.startswith("file://")


@pytest.mark.parametrize("ref", ["v1.0.0", "main", "release/2.x", "1.2.3", "a" * 40])
def test_valid_refs(ref: str) -> None:
    assert validate_ref(ref) == ref


def test_sha_is_lowercased() -> None:
    assert validate_ref("A" * 40) == "a" * 40


@pytest.mark.parametrize(
    "ref", ["--upload-pack=evil", "-x", "a..b", "a b", "x@{1}", "refs//x", "x.lock", "x/", "x;y"]
)
def test_invalid_refs(ref: str) -> None:
    with pytest.raises(SourcePolicyError):
        validate_ref(ref)


def test_empty_ref_means_head() -> None:
    assert validate_ref(None) is None
    assert validate_ref("  ") is None
