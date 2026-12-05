"""Run the live suite with a local daemon and private, daemon-visible test paths."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--vms", dest="mode", action="store_const", const=("--vms",), default=())
    checks.add_argument("--sandbox", dest="mode", action="store_const", const=("--sandbox",))
    mode = parser.parse_args().mode
    endpoint = os.environ.get("DOCKER_HOST")
    if os.environ.get("DOCKER_CONTEXT") or not endpoint:
        endpoint = subprocess.check_output(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], text=True).strip()
    if not endpoint.startswith("unix://"):
        raise SystemExit("Live acceptance tests require a local Docker daemon.")
    socket = Path(endpoint.removeprefix("unix://"))
    if not socket.is_socket():
        raise SystemExit(f"Live acceptance tests require a Docker socket at {socket}")
    with tempfile.TemporaryDirectory(prefix="devenv-toolchain-") as directory:
        iid_file = Path(directory) / "image"
        run("sh", "tools/template-toolchain.sh", "bootstrap", "--iidfile", iid_file, cwd=ROOT)
        image = iid_file.read_text().strip()
        if not image:
            raise SystemExit("Docker build did not record an image ID.")
    volume = "wa-" + secrets.token_hex(6)
    run("docker", "volume", "create", volume)
    try:
        # Child projects issue bind mounts to the same daemon. Their absolute paths
        # must exist there even when make was launched inside a development container.
        shared = subprocess.check_output(
            ["docker", "volume", "inspect", "-f", "{{.Mountpoint}}", volume], text=True).strip()
        uid_gid = f"{os.getuid()}:{os.getgid()}"
        paths = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
             "Makefile", "requirements-dev.txt", "copier.yml", "template", "tools", ".gitignore"], cwd=ROOT)
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive, mode="w") as tar:
                for name in paths.rstrip(b"\0").split(b"\0"):
                    path = ROOT / os.fsdecode(name)
                    if path.exists() or path.is_symlink():
                        tar.add(path, arcname=path.relative_to(ROOT), recursive=False)
            archive.seek(0)
            run("docker", "run", "--rm", "-i", "-v", f"{volume}:/checks", "--entrypoint", "sh",
                image, "-ec", 'cd /checks; mkdir src x11 agents; chmod 1777 x11; tar -xf - -C src; chown -R "$1" .',
                "sh", uid_gid, stdin=archive)
        device = ["--device", "/dev/kvm"] if Path("/dev/kvm").is_char_device() else []
        run("docker", "run", "--rm", "--init", "--network", "host", *device, "--user", uid_gid,
            "--group-add", str(socket.stat().st_gid), "-v", f"{socket}:{socket}", "-e", f"DOCKER_HOST=unix://{socket}",
            "-v", f"{volume}:{shared}", "--mount", f"type=volume,src={volume},dst=/tmp/.X11-unix,volume-subpath=x11",
            "-e", f"ACCEPTANCE_TMPDIR={shared}", "-e", f"DEVENV_X11_BIND_SOURCE={shared}/x11",
            "-e", f"DEVENV_SSH_AGENT_RUNTIME_DIR={shared}/agents",
            "-e", "ACCEPTANCE_DOCKER_HOST", "-w", f"{shared}/src", image, "python3", "tools/workspace-acceptance.py",
            *mode)
    finally:
        run("docker", "volume", "rm", volume)


if __name__ == "__main__":
    main()
