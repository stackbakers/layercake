"""Advisory source claims are exclusive across CLI processes."""

from __future__ import annotations

import os
import subprocess
import sys

from mdma.source_claim import SourceBusyError, claim_source
from tests.helpers import BaseCase

_HOLD_SCRIPT = (
    "import sys,time\n"
    "from mdma.source_claim import claim_source\n"
    "with claim_source(sys.argv[1]):\n"
    "    print('claimed', flush=True)\n"
    "    time.sleep(1.5)\n"
)


class SourceClaimCase(BaseCase):
    def test_claim_is_exclusive_until_released(self) -> None:
        runtime = self.path("runtime")
        os.mkdir(runtime, 0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=runtime)
        holder = subprocess.Popen(
            [sys.executable, "-c", _HOLD_SCRIPT, self.root],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.addCleanup(holder.kill)
        self.addCleanup(holder.wait)
        self.assertEqual(holder.stdout.readline().strip(), "claimed")

        checker = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys\n"
                "from mdma.source_claim import claim_source, SourceBusyError\n"
                "try:\n"
                "    with claim_source(sys.argv[1]):\n"
                "        pass\n"
                "except SourceBusyError:\n"
                "    raise SystemExit(17)\n"
                "raise SystemExit(0)\n",
                self.root,
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(checker.returncode, 17, checker.stderr)
        holder.wait(timeout=3)

        with claim_source(self.root):
            pass

    def test_canonical_aliases_share_a_claim(self) -> None:
        alias = os.path.join(self.root, "alias")
        os.symlink(self.root, alias)
        with claim_source(self.root):
            with self.assertRaises(SourceBusyError), claim_source(alias):
                pass

    def test_claim_requires_a_directory(self) -> None:
        file_path = self.path("file")
        with open(file_path, "wb") as stream:
            stream.write(b"x")
        with self.assertRaisesRegex(OSError, "directory root"):
            claim_source(file_path)

    def test_subdirectory_and_device_entrypoint_share_claim(self):
        from mdma.source_claim import claim_device
        child = self.path("DCIM")
        os.mkdir(child)
        with claim_source(self.root):
            with self.assertRaises(SourceBusyError), claim_source(child):
                pass
            with self.assertRaises(SourceBusyError), claim_device(os.stat(child).st_dev):
                pass

    def test_surviving_worker_retains_claim_after_supervisor_death(self):
        import time
        script = (
            "import os,sys,time\n"
            "from mdma.source_claim import claim_source\n"
            "claim = claim_source(sys.argv[1]).acquire()\n"
            "worker = os.fork()\n"
            "if worker == 0:\n"
            "    time.sleep(2)\n"
            "    os._exit(0)\n"
            "print(worker, flush=True)\n"
            "time.sleep(30)\n"
        )
        holder = subprocess.Popen([sys.executable, "-c", script, self.root],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: holder.poll() is None and holder.kill())
        worker = int(holder.stdout.readline())
        self.addCleanup(holder.stdout.close)
        self.addCleanup(lambda: self._stop_worker(worker))
        holder.kill()
        holder.wait(timeout=3)
        with self.assertRaises(SourceBusyError), claim_source(self.root):
            pass
        # Wait for the real worker exit; do not force-unlock its descriptor.
        deadline = time.monotonic() + 5
        while True:
            try:
                with claim_source(self.root):
                    break
            except SourceBusyError:
                if time.monotonic() > deadline:
                    self.fail("worker claim was not released after exit")
                time.sleep(0.05)

    @staticmethod
    def _stop_worker(pid):
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    def test_async_copied_context_cannot_reuse_claim(self):
        import asyncio

        from mdma.source_claim import source_claim_scope

        def other_request():
            with source_claim_scope(self.root):
                self.fail("independent request reused the claim")

        async def run():
            with claim_source(self.root):
                with self.assertRaises(SourceBusyError):
                    await asyncio.to_thread(other_request)

        asyncio.run(run())

    def test_explicit_claim_reuse_preserves_ownership(self):
        from mdma.source_claim import source_claim_scope
        with claim_source(self.root) as claim:
            with source_claim_scope(self.root, existing_claim=claim) as reused:
                self.assertIs(reused, claim)
            with self.assertRaises(SourceBusyError), claim_source(self.root):
                pass
        with self.assertRaises(ValueError), source_claim_scope(self.root, existing_claim=claim):
            pass
