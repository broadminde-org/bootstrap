"""Read-only, fail-closed admission of official coordinator release images.

Registry attestations are publisher metadata, not independently verified signatures.
Release discovery resolves to a verified immutable platform manifest.
"""

import argparse
import hashlib
import json
import platform
import re
import sys
import urllib.request
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

REPOSITORY = "ghcr.io/omnigent-ai/omnigent-server"
REGISTRY = "https://ghcr.io/v2/omnigent-ai/omnigent-server"
GITHUB = "https://api.github.com/repos/omnigent-ai/omnigent"
ACCEPT = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)
LIMIT = 16 * 1024 * 1024
Fetch = Callable[[str, dict[str, str]], bytes]


def resolve_release(request: str | None, *, fetch: Fetch | None = None) -> str:
    """Resolve an omitted pin from official stable metadata, without fallback."""
    if request is not None:
        if not isinstance(request, str) or not re.fullmatch(
            r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", request
        ):
            raise ValueError("versions.omnigent must be an exact X.Y.Z release string")
        return request
    metadata = checked_json(
        (fetch or http_read)(
            GITHUB + "/releases/latest",
            {
                "Accept": "application/vnd.github+json",
                "User-Agent": "bootstrap-release-admission",
            },
        )
    )
    tag = metadata.get("tag_name")
    if (
        metadata.get("draft") is not False
        or metadata.get("prerelease") is not False
        or not isinstance(tag, str)
        or not re.fullmatch(
            r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", tag
        )
    ):
        raise ValueError(
            "Official latest release metadata is not a stable exact release"
        )
    return tag[1:]


def http_read(url: str, headers: dict[str, str]) -> bytes:
    """Bound an HTTPS read; never consult Docker or local credential stores."""
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        # GHCR blob storage redirects are expected; HTTPS remains mandatory.
        if not response.url.startswith("https://"):
            raise ValueError("Insecure registry response")
        content = response.read(LIMIT + 1)
    if len(content) > LIMIT:
        raise ValueError("Registry document exceeds admission limit")
    return content


def digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def checked_json(content: bytes, expected: str | None = None) -> dict:
    if expected is not None and digest(content) != expected:
        raise ValueError("Registry content digest mismatch")
    value = json.loads(content)
    if not isinstance(value, dict):
        raise TypeError("Expected a JSON object")
    return value


def check_digest(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        raise ValueError("Invalid SHA256 descriptor")
    return value


def host_arch(machine: str | None = None) -> str:
    machine = machine or platform.machine()
    aliases = {
        "x86_64": "amd64",
        "amd64": "amd64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }
    if machine not in aliases or platform.system() != "Linux":
        raise ValueError("Unsupported Linux host architecture")
    return aliases[machine]


def validate_release(
    release: str,
    image: str | None = None,
    *,
    machine: str | None = None,
    fetch: Fetch | None = None,
) -> dict:
    """Verify exact inputs, manifest bytes, platform, SPDX and GitHub tag commit.

    Inject ``fetch(url, headers) -> bytes`` for entirely offline validation.
    No image pull, activation, configuration read or credential persistence occurs.
    """
    if not isinstance(release, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", release
    ):
        raise ValueError("An exact numeric X.Y.Z release is required")
    prefix = REPOSITORY + "@"
    if image is not None and (
        not isinstance(image, str) or not image.startswith(prefix)
    ):
        raise ValueError("An official digest-pinned image is required")
    selected = check_digest(image[len(prefix) :]) if image is not None else None
    arch = host_arch(machine)
    fetch = fetch or http_read
    headers = {"Accept": ACCEPT, "User-Agent": "bootstrap-release-admission"}
    token_doc = checked_json(
        fetch(
            "https://ghcr.io/token?service=ghcr.io&scope=repository:omnigent-ai/omnigent-server:pull",
            headers,
        )
    )
    token = token_doc.get("token")
    if not isinstance(token, str) or not token or "\n" in token or "\r" in token:
        raise ValueError("Anonymous registry authorization unavailable")
    registry_headers = headers | {"Authorization": "Bearer " + token}
    discovery_tag = "v" + release

    def registry(kind: str, reference: str) -> dict:
        if reference != discovery_tag:
            check_digest(reference)
        raw = fetch(f"{REGISTRY}/{kind}/{reference}", registry_headers)
        return checked_json(raw, None if reference == discovery_tag else reference)

    requested = registry("manifests", selected or discovery_tag)
    # BuildKit stores attestations alongside platform manifests in its index.
    index = (
        requested if "manifests" in requested else registry("manifests", discovery_tag)
    )
    descriptors = index.get("manifests")
    if not isinstance(descriptors, list) or not 1 <= len(descriptors) <= 32:
        raise ValueError("Missing or oversized attestation discovery index")
    matches = [
        entry
        for entry in descriptors
        if entry.get("platform", {}).get("os") == "linux"
        and entry.get("platform", {}).get("architecture") == arch
        and ("manifests" in requested or entry.get("digest") == selected)
    ]
    if len(matches) != 1:
        raise ValueError("Requested digest has no unique matching Linux platform")
    manifest_digest = check_digest(matches[0]["digest"])
    if image is None:
        image = prefix + manifest_digest
    manifest = (
        requested
        if manifest_digest == selected
        else registry("manifests", manifest_digest)
    )
    config_digest = check_digest(manifest.get("config", {}).get("digest"))
    config = registry("blobs", config_digest)
    if config.get("os") != "linux" or config.get("architecture") != arch:
        raise ValueError("Image config does not match the Linux host")
    runtime = config.get("config", {})
    if (
        runtime.get("Cmd") != ["python", "/app/entrypoint.py"]
        or runtime.get("Entrypoint")
        or runtime.get("User") not in (None, "", "0", "0:0", "root")
    ):
        raise ValueError("Unsupported coordinator entrypoint or storage identity")
    attestations = [
        entry
        for entry in descriptors
        if entry.get("annotations", {}).get("vnd.docker.reference.type")
        == "attestation-manifest"
        and entry.get("annotations", {}).get("vnd.docker.reference.digest")
        == manifest_digest
    ]
    if len(attestations) != 1:
        raise ValueError("Missing or ambiguous official registry attestation")
    attestation_digest = check_digest(attestations[0]["digest"])
    attestation = registry("manifests", attestation_digest)
    layers = attestation.get("layers", [])
    spdx_layers = [
        layer
        for layer in layers
        if layer.get("annotations", {}).get("in-toto.io/predicate-type")
        == "https://spdx.dev/Document"
    ]
    if len(spdx_layers) != 1:
        raise ValueError("Missing or ambiguous SPDX attestation")
    statement = registry("blobs", check_digest(spdx_layers[0]["digest"]))
    subjects = statement.get("subject", [])
    if not any(
        subject.get("digest", {}).get("sha256") == manifest_digest[7:]
        for subject in subjects
    ):
        raise ValueError("Attestation does not bind the selected manifest")
    if statement.get("predicateType") != "https://spdx.dev/Document":
        raise ValueError("Unexpected attestation predicate")
    github_headers = headers | {"Accept": "application/vnd.github+json"}
    tag = checked_json(fetch(f"{GITHUB}/git/ref/tags/v{release}", github_headers)).get(
        "object", {}
    )
    # Resolve annotated tags, with a strict bound rather than recursive guessing.
    for _ in range(4):
        if tag.get("type") == "commit":
            break
        if tag.get("type") != "tag" or not re.fullmatch(
            r"[0-9a-f]{40}", tag.get("sha", "")
        ):
            raise ValueError("GitHub release tag does not resolve to a commit")
        tag = checked_json(
            fetch(f"{GITHUB}/git/tags/{tag['sha']}", github_headers)
        ).get("object", {})
    commit = tag.get("sha", "")
    if tag.get("type") != "commit" or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("GitHub release commit unavailable")
    names = set()
    for subject in subjects:
        if subject.get("digest", {}).get("sha256") != manifest_digest[7:]:
            continue
        name = urlsplit(subject.get("name", ""))
        if name.scheme == "pkg" and parse_qs(name.query).get("platform") == [
            "linux/" + arch
        ]:
            names.add(name.path)
    expected_release = "docker/" + REPOSITORY + "@v" + release
    expected_sha = "docker/" + REPOSITORY + "@sha-" + commit[:7]
    if expected_release not in names or expected_sha not in names:
        raise ValueError("SPDX image release/source association mismatch")
    packages = [
        package
        for package in statement.get("predicate", {}).get("packages", [])
        if package.get("name") == "omnigent"
    ]
    if not packages or any(
        package.get("versionInfo") != release for package in packages
    ):
        raise ValueError("SPDX application package release mismatch")
    return {
        "release": release,
        "image": image,
        "architecture": arch,
        "manifest_digest": manifest_digest,
        "attestation_digest": attestation_digest,
        "source_commit": commit,
        "source_association": "registry-spdx-short-sha",
        "container_uid": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True)
    parser.add_argument("--image")
    parser.add_argument("--arch", choices=["amd64", "arm64"])
    args = parser.parse_args(argv)
    try:
        if args.arch is not None and args.arch != host_arch():
            raise ValueError("Explicit architecture does not match this host")
        receipt = validate_release(args.release, args.image)
    except Exception:  # noqa: BLE001 - CLI boundary must screen all remote errors.
        # Do not disclose response bodies, authorization, config or tracebacks.
        print("Official release/image admission failed", file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
