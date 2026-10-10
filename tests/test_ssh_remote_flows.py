"""Remote SSH acceptance against the minimal helper-free ssh-test service.

These flows run against the externally provisioned ssh-test service (see
``scripts/testenv/ssh_service.py`` and the run manifest they emit). The
suite is skipped as a whole when no run manifest is declared; the strict
runner (``make test-ssh-remote``) already fails earlier in that case, so
skips here never downgrade required acceptance.

All server-side assertions go through the fixture interface in
``tests.remote_ssh_fixture`` - server paths are not local paths.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import unittest
import uuid
from unittest.mock import patch

from mdma.ssh_target import (
    SshConnectionError,
    SshTargetBackend,
    SshTargetProfile,
)
from tests import remote_ssh_fixture
from tests.helpers import BaseCase, write

SSH_EXECUTABLE = shutil.which("ssh") or "/usr/bin/ssh"

MANIFEST_ENV = "MDMA_SSH_TEST_MANIFEST"

#: Staging barrier: at least one staged file larger than this many bytes
#: proves an active writer mid-transfer.
WRITER_BARRIER_BYTES = 400_000

_LARGE_MEDIA = b"x" * (WRITER_BARRIER_BYTES + 400_000)


class _ExternalUnavailable(unittest.SkipTest):
    pass


class ExternalServiceCase(BaseCase):
    """Base case bound to one external ssh-test service per class."""

    external = None

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.external = remote_ssh_fixture.load_external_server(
                os.environ.get(MANIFEST_ENV, "")
            )
        except remote_ssh_fixture.ExternalServerUnavailable as exc:
            raise _ExternalUnavailable(str(exc)) from exc

    @classmethod
    def tearDownClass(cls) -> None:
        cls.external = None

    # -- CLI plumbing (mirrors the localhost remote CLI case) --------------

    def _ssh_config(
        self, user: str, host: str, port: int, known_hosts: str | None = None
    ) -> str:
        directory = self.path("ssh")
        os.makedirs(directory, mode=0o700, exist_ok=True)
        body = (
            f"Host mdma-remote\n"
            f"    HostName {host}\n"
            f"    Port {port}\n"
            f"    User {user}\n"
            f"    IdentityFile {self.external.users[user]['key']}\n"
            "    IdentitiesOnly yes\n"
            f"    UserKnownHostsFile {known_hosts or self.external.known_hosts}\n"
            "    GlobalKnownHostsFile /dev/null\n"
            "    StrictHostKeyChecking yes\n"
        )
        path = os.path.join(directory, f"config-{user}-{port}")
        write(path.encode(), body.encode())
        os.chmod(path, 0o600)
        return path

    def _proxy_known_hosts(self, host: str, port: int) -> str:
        """Trust the GENERATED server host key for the proxy endpoint too.

        The proxy terminates nothing: it forwards the same server host key,
        so the same public key must be pinned for the proxy's endpoint or
        strict host-key checking would reject a legitimate connection.
        """
        public_key_path = self.external.manifest.get("host_key_public") or os.path.join(
            self.external.manifest["run_dir"], "keys", "ssh_host_ed25519_key.pub"
        )
        with open(public_key_path, encoding="ascii") as stream:
            public = stream.read().strip()
        path = self.path("proxy_known_hosts")
        entry = f"[{host}]:{port} {public}\n"
        with open(path, "w", encoding="ascii") as stream:
            stream.write(entry)
        os.chmod(path, 0o600)
        return path

    def _cli_environment(
        self,
        user: str,
        host: str,
        port: int,
        remote_root: str,
        timeout: float = 30.0,
        known_hosts: str | None = None,
    ):
        config_path = self._ssh_config(user, host, port, known_hosts=known_hosts)
        wrapper_dir = self.path("ssh-wrapper")
        os.makedirs(wrapper_dir, exist_ok=True)
        wrapper = os.path.join(wrapper_dir, "ssh")
        write(
            wrapper.encode(),
            f'#!/bin/sh\nexec {SSH_EXECUTABLE} -F {config_path} "$@"\n'.encode(),
        )
        os.chmod(wrapper, 0o755)
        config = self.write_config(
            "version = 1\n"
            "[profiles.remote.target]\n"
            'kind = "ssh"\n'
            f'root = "{remote_root}"\n'
            'host = "mdma-remote"\n'
            f"port = {port}\n"
            "\n[profiles.remote.transfer]\n"
            f"timeout_seconds = {timeout}\n"
        )
        environment = dict(os.environ)
        environment["PATH"] = wrapper_dir + os.pathsep + os.environ["PATH"]
        return environment, config

    def _run_cli(self, environment: dict, *args: str):
        with patch.dict(os.environ, environment):
            return self.run_cli(*args)


class HelperFreeServerCase(ExternalServiceCase):
    """The server must not provide mdma, Python or rsync."""

    def test_helper_tools_are_absent_and_account_shells_match(self) -> None:
        results = []
        for user, expected_shell in self.external.users.items():
            shell = self.external.run_remote("echo $SHELL", user=user)
            self.assertEqual(shell.returncode, 0, shell.stderr)
            self.assertEqual(
                shell.stdout.strip(),
                expected_shell["shell"],
                f"{user} must use {expected_shell['shell']} as its account shell",
            )
            results.append(user)
        self.assertEqual(sorted(results), ["testbash", "testzsh"])
        for command in (
            "command -v python3",
            "command -v python",
            "command -v rsync",
            "command -v mdma",
        ):
            executed = self.external.run_remote(command)
            self.assertNotEqual(
                executed.returncode, 0, f"{command} must not succeed on the test server"
            )


class SharedRemoteFlowCase(ExternalServiceCase):
    """Import/index/verify/eligible flows for every remote account shell."""

    def _flow(self, user: str) -> None:
        external = self.external
        previous_user = external.user
        external.user = user
        self.addCleanup(setattr, external, "user", previous_user)
        root = external.create_root(f"flow-{user}")
        source = self.make_source({"DCIM/DSC0001.ARW": b"photo-bytes"})
        environment, config = self._cli_environment(user, external.host, external.port, root)

        code, _out, err = self._run_cli(
            environment, "init-target", "--profile", "remote", "--config", config, "--json"
        )
        self.assertEqual(code, 0, err)

        code, out, err = self._run_cli(
            environment,
            "import",
            source,
            "--profile",
            "remote",
            "--config",
            config,
            "--json",
        )
        self.assertEqual(err, "")
        result = json.loads(out)
        self.assertEqual(result["status"], "completed")
        job_id = result["job_id"]

        landed = [
            rel
            for rel, is_dir in external.walk(root)
            if not is_dir and not rel.startswith(".mdma")
        ]
        self.assertEqual(len(landed), 1)
        self.assertEqual(external.read_bytes(os.path.join(root, landed[0])), b"photo-bytes")

        code, out, err = self._run_cli(
            environment,
            "index-target",
            "--profile",
            "remote",
            "--config",
            config,
            "--json",
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.archive-index")

        code, out, err = self._run_cli(
            environment,
            "verify",
            job_id,
            "--profile",
            "remote",
            "--config",
            config,
            "--json",
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["schema"], "mdma.verify-result")

        code, out, err = self._run_cli(
            environment,
            "eligible",
            source,
            "--profile",
            "remote",
            "--config",
            config,
            "--json",
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(json.loads(out)["whole_card_covered"])
        external.remove_root(root)

    def test_import_index_verify_eligible_for_bash_account(self) -> None:
        self._flow("testbash")

    def test_import_index_verify_eligible_for_zsh_account(self) -> None:
        self._flow("testzsh")


class RealConnectionLossCase(ExternalServiceCase):
    """A real mid-write connection cut with an unproven writer."""

    def test_mid_write_cut_retains_ambiguous_attempt_and_recovers_fresh(self) -> None:
        external = self.external
        root = external.create_root("cut")
        source = self.make_source({"DCIM/BIG.ARW": _LARGE_MEDIA})
        proxy = remote_ssh_fixture.CuttingProxy(external.host, external.port)
        proxy.start()
        try:
            # Deterministic barrier: only a connection that actually
            # uploads payload (the writer) may be cut; capability/identity
            # connections of the same SSH client stay untouched. The cut
            # additionally requires the server-side staging to demonstrably
            # hold an in-flight file.
            checked = {"last": 0.0}

            def barrier(up_bytes: int, down_bytes: int) -> bool:
                if up_bytes < 512 * 1024:
                    return False  # idle/preflight connection: never cut
                now = time.monotonic()
                if now - checked["last"] < 0.2:
                    return False
                checked["last"] = now
                probe = external.run_remote(
                    f"find {root}/.mdma/staging -type f -size +{WRITER_BARRIER_BYTES}c "
                    "2>/dev/null | head -n 1",
                    user="testbash",
                )
                return probe.returncode == 0 and bool(probe.stdout.strip())

            proxy.cut_when(barrier)
            proxy_known_hosts = self._proxy_known_hosts(proxy.bind, proxy.listen_port)
            environment, config = self._cli_environment(
                "testbash",
                proxy.bind,
                proxy.listen_port,
                root,
                known_hosts=proxy_known_hosts,
            )
            code, _out, err = self._run_cli(
                environment, "init-target", "--profile", "remote", "--config", config, "--json"
            )
            self.assertEqual(code, 0, err)
            code, out, err = self._run_cli(
                environment,
                "import",
                source,
                "--profile",
                "remote",
                "--config",
                config,
                "--json",
            )
            self.assertTrue(proxy.wait_for_cut(timeout=120), "proxy never cut the connection")
            interrupted = None
            try:
                interrupted = json.loads(out)
            except ValueError:
                interrupted = None
            # Confirmation must be withheld: the run did not complete.
            self.assertTrue(
                interrupted is None or interrupted.get("status") != "completed",
                "a cut connection must not report a completed import",
            )
        finally:
            proxy.stop()

        # The attempt stays ambiguous: staging exists, writer exit unproven.
        staging = external.run_remote(
            f"find {root}/.mdma/staging -type f 2>/dev/null | head -n 1", user="testzsh"
        )
        self.assertEqual(staging.returncode, 0)
        self.assertTrue(
            staging.stdout.strip(),
            "the interrupted attempt must retain its staging for reconciliation",
        )

        # Fresh recovery: a new import completes and exactly one media file
        # lands; nothing was overwritten or duplicated.
        environment, config = self._cli_environment(
            "testbash", external.host, external.port, root
        )
        code, out, err = self._run_cli(
            environment,
            "import",
            source,
            "--profile",
            "remote",
            "--config",
            config,
            "--json",
        )
        result = json.loads(out)
        self.assertEqual(result["status"], "completed")
        job_id = result["job_id"]
        landed = [
            rel
            for rel, is_dir in external.walk(root)
            if not is_dir and not rel.startswith(".mdma")
        ]
        self.assertEqual(len(landed), 1)
        self.assertEqual(
            external.read_bytes(os.path.join(root, landed[0])), _LARGE_MEDIA
        )
        code, out, err = self._run_cli(
            environment,
            "verify",
            job_id,
            "--profile",
            "remote",
            "--config",
            config,
            "--json",
        )
        self.assertEqual(code, 0, err)
        external.remove_root(root)


class RemoteAcknowledgementLossCase(ExternalServiceCase):
    """Real transport loss after remote publication and receipt durability."""

    def _backend_through_proxy(self, root: str, proxy):
        known_hosts = self._proxy_known_hosts(proxy.bind, proxy.listen_port)
        options = dict(self.external.options_for("testbash"))
        options.update(
            UserKnownHostsFile=known_hosts,
            GlobalKnownHostsFile="/dev/null",
            StrictHostKeyChecking="yes",
        )
        profile = SshTargetProfile.from_values(
            proxy.bind, root, user="testbash", port=proxy.listen_port
        )
        return SshTargetBackend(profile, extra_options=tuple(options.items()))

    def test_publish_and_receipt_ack_loss_reconcile_on_helper_free_server(self) -> None:
        external = self.external

        # Lose the publication response only after the final path is visible.
        publish_root = external.create_root("publish-ack-loss")
        self.addCleanup(external.remove_root, publish_root)
        proxy = remote_ssh_fixture.CuttingProxy(external.host, external.port)
        proxy.start()
        destination = b"2026/01/ack-lost.jpg"
        try:
            backend = self._backend_through_proxy(publish_root, proxy)
            job_id, attempt_id = str(uuid.uuid4()), str(uuid.uuid4())
            staging = backend.create_staging(job_id, attempt_id)
            backend.write(staging, b"durable publication payload")
            backend.flush(staging)
            final_path = os.path.join(publish_root, os.fsdecode(destination))
            proxy.cut_when(
                lambda _up, down: down > 0 and external.exists(final_path)
            )
            with self.assertRaises(SshConnectionError):
                backend.publish_no_replace(staging, destination)
            self.assertTrue(proxy.wait_for_cut(timeout=30), "publish ACK was not cut")
            self.assertTrue(backend._attempts[attempt_id].ambiguous)
        finally:
            proxy.stop()
        self.assertEqual(external.read_bytes(final_path), b"durable publication payload")
        fresh = SshTargetBackend(
            SshTargetProfile.from_values(
                external.host, publish_root, "testbash", external.port
            ),
            extra_options=external.options_for("testbash"),
        )
        digest, size, _before, _after = fresh.hash(destination)
        self.assertEqual(size, len(b"durable publication payload"))
        self.assertEqual(
            digest, hashlib.sha256(b"durable publication payload").hexdigest()
        )

        # Repeat for the receipt path; a fresh backend must see exactly one
        # receipt with byte-identical contents after the response is dropped.
        receipt_root = external.create_root("receipt-ack-loss")
        self.addCleanup(external.remove_root, receipt_root)
        receipt_proxy = remote_ssh_fixture.CuttingProxy(external.host, external.port)
        receipt_proxy.start()
        receipt_job, receipt_attempt = str(uuid.uuid4()), str(uuid.uuid4())
        payload = json.dumps(
            {"schema": "mdma.group-receipt", "job_id": receipt_job, "members": []},
            separators=(",", ":"),
        ).encode()
        receipt_dir = os.path.join(receipt_root, ".mdma", "receipts", receipt_job)
        try:
            backend = self._backend_through_proxy(receipt_root, receipt_proxy)

            def receipt_is_durable(_up: int, down: int) -> bool:
                if not down or not external.exists(receipt_dir):
                    return False
                result = external.run_remote(
                    f"find {receipt_dir} -type f -name '*.json' -print -quit"
                )
                return bool(result.stdout.strip())

            receipt_proxy.cut_when(receipt_is_durable)
            with self.assertRaises(SshConnectionError):
                backend.write_receipt(
                    receipt_job, "ack-loss", receipt_attempt, payload
                )
            self.assertTrue(
                receipt_proxy.wait_for_cut(timeout=30), "receipt ACK was not cut"
            )
        finally:
            receipt_proxy.stop()
        fresh_receipts = SshTargetBackend(
            SshTargetProfile.from_values(
                external.host, receipt_root, "testbash", external.port
            ),
            extra_options=external.options_for("testbash"),
        )
        found = fresh_receipts.receipt_paths(receipt_job)
        self.assertEqual(len(found), 1)
        self.assertEqual(fresh_receipts.read_receipt(found[0]), payload)


class HostKeyAndCredentialCase(ExternalServiceCase):
    """Unknown/changed host keys and unavailable credentials fail closed."""

    def profile(self, root: str) -> SshTargetProfile:
        return SshTargetProfile.from_values(
            self.external.host, root, user="testbash", port=self.external.port
        )

    def test_unknown_host_key_is_rejected_before_any_transfer(self) -> None:
        empty_known_hosts = self.path("empty_known_hosts")
        write(empty_known_hosts.encode(), b"")
        options = (
            ("IdentityFile", self.external.users["testbash"]["key"]),
            ("IdentitiesOnly", "yes"),
            ("UserKnownHostsFile", empty_known_hosts),
            ("GlobalKnownHostsFile", "/dev/null"),
            ("StrictHostKeyChecking", "yes"),
            ("BatchMode", "yes"),
        )
        root = self.external.create_root("unknown-key")
        try:
            backend = SshTargetBackend(self.profile(root), extra_options=options)
            with self.assertRaises(SshConnectionError) as caught:
                backend.validate()
            self.assertIn("host key", str(caught.exception).lower())
            self.assertFalse(
                any(not is_dir for _rel, is_dir in self.external.walk(root)),
                "no transfer may happen before the host key is trusted",
            )
        finally:
            self.external.remove_root(root)

    def test_changed_host_key_is_rejected(self) -> None:
        stale_known_hosts = self.path("stale_known_hosts")
        generated = subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.path("other_host_key")],
            capture_output=True,
            check=False,
        )
        self.assertEqual(generated.returncode, 0, generated.stderr)
        with open(self.path("other_host_key.pub"), encoding="ascii") as stream:
            wrong_public = stream.read().strip()
        write(
            stale_known_hosts.encode(),
            f"[{self.external.host}]:{self.external.port} {wrong_public}\n".encode(),
        )
        options = (
            ("IdentityFile", self.external.users["testbash"]["key"]),
            ("IdentitiesOnly", "yes"),
            ("UserKnownHostsFile", stale_known_hosts),
            ("GlobalKnownHostsFile", "/dev/null"),
            ("StrictHostKeyChecking", "yes"),
            ("BatchMode", "yes"),
        )
        root = self.external.create_root("changed-key")
        try:
            backend = SshTargetBackend(self.profile(root), extra_options=options)
            with self.assertRaises(SshConnectionError) as caught:
                backend.validate()
            self.assertIn("host key", str(caught.exception).lower())
        finally:
            self.external.remove_root(root)

    def test_unavailable_credentials_fail_explicitly(self) -> None:
        missing_key = self.path("absent-identity")
        options = (
            ("IdentityFile", missing_key),
            ("IdentitiesOnly", "yes"),
            ("UserKnownHostsFile", self.external.known_hosts),
            ("GlobalKnownHostsFile", "/dev/null"),
            ("StrictHostKeyChecking", "yes"),
            ("BatchMode", "yes"),
        )
        root = self.external.create_root("no-creds")
        try:
            backend = SshTargetBackend(self.profile(root), extra_options=options)
            with self.assertRaises(SshConnectionError) as caught:
                backend.validate()
            self.assertIn("authentication", str(caught.exception).lower())
        finally:
            self.external.remove_root(root)


if __name__ == "__main__":
    unittest.main()
