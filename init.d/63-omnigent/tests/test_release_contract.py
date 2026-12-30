"""Release admission regressions, with all HTTP responses supplied offline."""

import contextlib
import importlib.util
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "release_contract", Path(__file__).resolve().parents[1] / "release_contract.py"
)
r = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(r)
COMMIT = "243ad3ceda26e43f6de6c960dba7e2333c029199"


class ReleaseAdmission(unittest.TestCase):
    def test_missing_pin_resolves_official_stable(self):
        calls = []

        def fetch(url, headers):
            calls.append(url)
            return b'{"tag_name":"v0.27.0","draft":false,"prerelease":false}'

        self.assertEqual(r.resolve_release(None, fetch=fetch), "0.27.0")
        self.assertEqual(calls, [r.GITHUB + "/releases/latest"])

    def test_stable_resolution_refuses_invalid_metadata_and_network(self):
        for payload in (
            b"[]",
            b"broken",
            b"{}",
            b'{"tag_name":"v0.28.0rc1","draft":false,"prerelease":false}',
            b'{"tag_name":"v0.28.0","draft":false,"prerelease":true}',
            b'{"tag_name":"v0.28.0","draft":true,"prerelease":false}',
        ):
            with (
                self.subTest(payload=payload),
                self.assertRaises((ValueError, TypeError)),
            ):
                r.resolve_release(None, fetch=lambda *_, value=payload: value)
        with self.assertRaises(OSError):
            r.resolve_release(None, fetch=lambda *_: (_ for _ in ()).throw(OSError()))

    def test_explicit_pin_does_not_discover(self):
        self.assertEqual(
            r.resolve_release("0.26.0", fetch=lambda *_: self.fail("fetch")), "0.26.0"
        )
        for value in ("latest", "", "0.27", "0.28.0rc1", 27):
            with self.subTest(value=value), self.assertRaises(ValueError):
                r.resolve_release(value, fetch=lambda *_: self.fail("fetch"))

    def fixture(
        self,
        *,
        arch="amd64",
        version="0.27.0",
        sha=COMMIT[:7],
        subject_digest=None,
        package_version="0.27.0",
        runtime_config=None,
    ):
        documents = {}

        def store(kind, value):
            raw = json.dumps(value).encode()
            identifier = r.digest(raw)
            documents[f"{r.REGISTRY}/{kind}/{identifier}"] = raw
            return identifier

        config = store(
            "blobs",
            {
                "os": "linux",
                "architecture": arch,
                "config": runtime_config or {"Cmd": ["python", "/app/entrypoint.py"]},
            },
        )
        manifest = store(
            "manifests", {"schemaVersion": 2, "config": {"digest": config}}
        )
        subjects = [
            {
                "name": f"pkg:docker/{r.REPOSITORY}@{tag}?platform=linux%2F{arch}",
                "digest": {"sha256": subject_digest or manifest[7:]},
            }
            for tag in ["v" + version, "sha-" + sha]
        ]
        statement = store(
            "blobs",
            {
                "predicateType": "https://spdx.dev/Document",
                "subject": subjects,
                "predicate": {
                    "packages": [{"name": "omnigent", "versionInfo": package_version}]
                },
            },
        )
        attestation = store(
            "manifests",
            {
                "layers": [
                    {
                        "digest": statement,
                        "annotations": {
                            "in-toto.io/predicate-type": "https://spdx.dev/Document"
                        },
                    }
                ]
            },
        )
        index_value = {
            "manifests": [
                {"digest": manifest, "platform": {"os": "linux", "architecture": arch}},
                {
                    "digest": attestation,
                    "annotations": {
                        "vnd.docker.reference.type": "attestation-manifest",
                        "vnd.docker.reference.digest": manifest,
                    },
                },
            ]
        }
        index = store("manifests", index_value)
        documents[r.REGISTRY + "/manifests/v0.27.0"] = json.dumps(index_value).encode()
        documents[r.GITHUB + "/git/ref/tags/v0.27.0"] = json.dumps(
            {"object": {"type": "commit", "sha": COMMIT}}
        ).encode()
        documents[
            "https://ghcr.io/token?service=ghcr.io&scope=repository:omnigent-ai/omnigent-server:pull"
        ] = b'{"token":"anonymous-test"}'
        calls = []

        def fetch(url, headers):
            calls.append(url)
            return documents[url]

        return documents, fetch, manifest, index, calls

    def test_exact_manifest_admitted(self):
        _, fetch, manifest, _, calls = self.fixture()
        result = r.validate_release(
            "0.27.0", r.REPOSITORY + "@" + manifest, machine="amd64", fetch=fetch
        )
        self.assertEqual(result["source_commit"], COMMIT)
        self.assertEqual(result["manifest_digest"], manifest)
        self.assertFalse(any("tags/list" in url for url in calls))
        self.assertIn(r.REGISTRY + "/manifests/v0.27.0", calls)
        self.assertFalse(any(url.endswith("/latest") for url in calls))

    def test_release_only_resolves_verified_platform_digest(self):
        for arch, machine in (("amd64", "x86_64"), ("arm64", "aarch64")):
            with self.subTest(arch=arch):
                _, fetch, manifest, _, calls = self.fixture(arch=arch)
                result = r.validate_release("0.27.0", machine=machine, fetch=fetch)
                self.assertEqual(result["image"], r.REPOSITORY + "@" + manifest)
                self.assertEqual(result["architecture"], arch)
                self.assertIn(r.REGISTRY + "/manifests/" + manifest, calls)

    def test_automatic_resolution_refuses_missing_or_ambiguous_platform(self):
        for duplicate in (False, True):
            documents, fetch, _, _, _ = self.fixture()
            url = r.REGISTRY + "/manifests/v0.27.0"
            index = json.loads(documents[url])
            if duplicate:
                index["manifests"].append(index["manifests"][0])
            else:
                index["manifests"][0]["platform"]["architecture"] = "arm64"
            documents[url] = json.dumps(index).encode()
            with self.subTest(duplicate=duplicate), self.assertRaises(ValueError):
                r.validate_release("0.27.0", machine="amd64", fetch=fetch)

    def test_automatic_resolution_preserves_evidence_checks(self):
        for changes in ({"package_version": "0.26.0"}, {"sha": "abcdef0"}):
            _, fetch, _, _, _ = self.fixture(**changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                r.validate_release("0.27.0", machine="amd64", fetch=fetch)
        with self.assertRaises(OSError):
            r.validate_release(
                "0.27.0", fetch=lambda *_: (_ for _ in ()).throw(OSError())
            )

    def test_unsupported_entrypoint_or_identity_refused(self):
        for runtime in (
            {"Cmd": ["sh"]},
            {"Cmd": ["python", "/app/entrypoint.py"], "User": "1000"},
            {"Cmd": ["python", "/app/entrypoint.py"], "Entrypoint": ["sh"]},
        ):
            with self.subTest(runtime=runtime):
                _, fetch, manifest, _, _ = self.fixture(runtime_config=runtime)
                with self.assertRaises(ValueError):
                    r.validate_release(
                        "0.27.0",
                        r.REPOSITORY + "@" + manifest,
                        machine="amd64",
                        fetch=fetch,
                    )

    def test_exact_index_admitted_without_mutable_discovery(self):
        _, fetch, manifest, index, calls = self.fixture()
        result = r.validate_release(
            "0.27.0", r.REPOSITORY + "@" + index, machine="amd64", fetch=fetch
        )
        self.assertEqual(result["manifest_digest"], manifest)
        self.assertFalse(any(url.endswith("latest") for url in calls))

    def test_arm64(self):
        _, fetch, manifest, _, _ = self.fixture(arch="arm64")
        result = r.validate_release(
            "0.27.0", r.REPOSITORY + "@" + manifest, machine="aarch64", fetch=fetch
        )
        self.assertEqual(result["architecture"], "arm64")

    def test_invalid_inputs_never_fetch(self):
        for release, image in [
            ("latest", r.REPOSITORY + "@sha256:" + "a" * 64),
            ("v0.27.0", r.REPOSITORY + ":v0.27.0"),
            ("0.27", r.REPOSITORY + "@sha256:" + "a" * 64),
            ("0.27.0", "evil.example/image@sha256:" + "a" * 64),
            ("00.27.0", r.REPOSITORY + "@sha256:" + "a" * 64),
        ]:
            with (
                self.subTest(release=release, image=image),
                self.assertRaises(ValueError),
            ):
                r.validate_release(
                    release, image, fetch=lambda *_: self.fail("HTTP called")
                )

    def test_mismatched_association_refused(self):
        for changes in [
            {"version": "0.26.0"},
            {"sha": "abcdef0"},
            {"subject_digest": "a" * 64},
            {"package_version": "0.26.0"},
            {"arch": "arm64"},
        ]:
            with self.subTest(changes=changes):
                _, fetch, manifest, _, _ = self.fixture(**changes)
                with self.assertRaises(ValueError):
                    r.validate_release(
                        "0.27.0",
                        r.REPOSITORY + "@" + manifest,
                        machine="amd64",
                        fetch=fetch,
                    )

    def test_manifest_digest_tampering_refused(self):
        documents, fetch, manifest, _, _ = self.fixture()
        documents[r.REGISTRY + "/manifests/" + manifest] += b" "
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            r.validate_release(
                "0.27.0", r.REPOSITORY + "@" + manifest, machine="amd64", fetch=fetch
            )

    def test_config_and_attestation_content_digests_checked(self):
        for kind in ["config", "attestation"]:
            documents, fetch, manifest, _, _ = self.fixture()
            image = json.loads(documents[r.REGISTRY + "/manifests/" + manifest])
            index = json.loads(documents[r.REGISTRY + "/manifests/v0.27.0"])
            url = (
                r.REGISTRY + "/blobs/" + image["config"]["digest"]
                if kind == "config"
                else r.REGISTRY + "/manifests/" + index["manifests"][1]["digest"]
            )
            documents[url] += b" "
            with (
                self.subTest(kind=kind),
                self.assertRaisesRegex(ValueError, "digest mismatch"),
            ):
                r.validate_release(
                    "0.27.0",
                    r.REPOSITORY + "@" + manifest,
                    machine="amd64",
                    fetch=fetch,
                )

    def test_annotated_github_tag_resolves_exact_commit(self):
        documents, fetch, manifest, _, calls = self.fixture()
        tag_sha = "b" * 40
        documents[r.GITHUB + "/git/ref/tags/v0.27.0"] = json.dumps(
            {"object": {"type": "tag", "sha": tag_sha}}
        ).encode()
        documents[r.GITHUB + "/git/tags/" + tag_sha] = json.dumps(
            {"object": {"type": "commit", "sha": COMMIT}}
        ).encode()
        result = r.validate_release(
            "0.27.0", r.REPOSITORY + "@" + manifest, machine="amd64", fetch=fetch
        )
        self.assertEqual(result["source_commit"], COMMIT)
        self.assertIn(r.GITHUB + "/git/tags/" + tag_sha, calls)

    def test_missing_exact_github_tag_never_falls_back(self):
        documents, fetch, manifest, _, calls = self.fixture()
        del documents[r.GITHUB + "/git/ref/tags/v0.27.0"]
        with self.assertRaises(KeyError):
            r.validate_release(
                "0.27.0", r.REPOSITORY + "@" + manifest, machine="amd64", fetch=fetch
            )
        self.assertFalse(any("releases/latest" in url for url in calls))

    def test_cli_cannot_override_actual_host_arch(self):
        with (
            patch.object(r, "host_arch", return_value="amd64"),
            patch.object(r, "validate_release") as validate,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(
                r.main(
                    ["--release", "0.27.0", "--image", "invalid", "--arch", "arm64"]
                ),
                1,
            )
        validate.assert_not_called()

    def test_discovery_never_substitutes_manifest(self):
        documents, fetch, manifest, _, _ = self.fixture()
        index = json.loads(documents[r.REGISTRY + "/manifests/v0.27.0"])
        index["manifests"][0]["digest"] = "sha256:" + "a" * 64
        documents[r.REGISTRY + "/manifests/v0.27.0"] = json.dumps(index).encode()
        with self.assertRaisesRegex(ValueError, "unique matching"):
            r.validate_release(
                "0.27.0", r.REPOSITORY + "@" + manifest, machine="amd64", fetch=fetch
            )

    def test_missing_or_duplicate_attestation_refused(self):
        for duplicate in [False, True]:
            documents, fetch, manifest, _, _ = self.fixture()
            index = json.loads(documents[r.REGISTRY + "/manifests/v0.27.0"])
            index["manifests"] = (
                index["manifests"] + [index["manifests"][1]]
                if duplicate
                else index["manifests"][:1]
            )
            documents[r.REGISTRY + "/manifests/v0.27.0"] = json.dumps(index).encode()
            with self.assertRaisesRegex(ValueError, "attestation"):
                r.validate_release(
                    "0.27.0",
                    r.REPOSITORY + "@" + manifest,
                    machine="amd64",
                    fetch=fetch,
                )

    def test_cli_failure_screened(self):
        output, errors = io.StringIO(), io.StringIO()
        with (
            patch.object(r, "validate_release", side_effect=RuntimeError("SECRET")),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            status = r.main(["--release", "0.27.0", "--image", "invalid"])
        self.assertEqual(status, 1)
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("SECRET", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
