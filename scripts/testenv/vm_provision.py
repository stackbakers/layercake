"""Provision owned Debian/KVM guests for real NFS and abrupt-restart tests.

The image is pinned and hash checked; cloud-init seeds carry generated SSH
keys and a private guest network. Disks and manifests remain in MDMA_VM_STATE.
Only explicitly provisioned, named test guests are started or stopped here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from . import powerloss, qemu, vmenv

IMAGE_NAME = "debian-13-genericcloud-amd64-20261001-2618.qcow2"
IMAGE_URL = "https://cdimage.debian.org/images/cloud/trixie/20261001-2618/" + IMAGE_NAME
IMAGE_SHA512 = (
    "f46f0671a6e5bdec5291ab8972bae2f10e5408c2f64a74078f11efc2f06a436a9d"
    "0313ed50e0472542eeabf780e9f7c792ac0a314c6c20507fcd9fd81b468c3d"
)
WORKSPACE = Path(__file__).resolve().parents[2]
NAMES = ("nfs-server", "nfs-client", "powerloss")
PORTS = {"nfs-server": 22221, "nfs-client": 22222, "powerloss": 22223}
PRIVATE_PORT = 22224
SERVER_IP = "192.168.76.1"
CLIENT_IP = "192.168.76.2"
ARCHIVE = "/srv/mdma-test-archive"
MOUNT = "/mnt/mdma-test-archive"


class ProvisionError(RuntimeError):
    pass


def run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=True, text=True, **kwargs)


def digest(path: Path) -> str:
    result = hashlib.sha512()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def image(root: Path) -> Path:
    directory = root / "images"
    directory.mkdir(exist_ok=True)
    path = directory / IMAGE_NAME
    if not path.exists():
        partial = path.with_suffix(".qcow2.partial")
        if not partial.exists() or digest(partial) != IMAGE_SHA512:
            print("Downloading pinned Debian cloud image", flush=True)
            with urllib.request.urlopen(IMAGE_URL, timeout=60) as response:
                with partial.open("wb") as output:
                    shutil.copyfileobj(response, output)
        if digest(partial) != IMAGE_SHA512:
            raise ProvisionError("Debian image SHA512 mismatch; download retained for inspection")
        partial.replace(path)
    if digest(path) != IMAGE_SHA512:
        raise ProvisionError("cached Debian image SHA512 mismatch; refusing to boot it")
    return path


def key(path: Path) -> None:
    if not path.exists():
        run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)])
    if not path.with_suffix(path.suffix + ".pub").exists():
        raise ProvisionError(f"public key missing for {path}")


def network_config(role: str) -> dict:
    suffix = {"nfs-server": "1", "nfs-client": "2", "powerloss": "3"}[role]
    interfaces = {
        "mgmt0": {
            "match": {"macaddress": f"52:54:00:76:00:{suffix}1"},
            "set-name": "mgmt0",
            "dhcp4": True,
        }
    }
    if role != "powerloss":
        ip = SERVER_IP if role == "nfs-server" else CLIENT_IP
        interfaces["private0"] = {
            "match": {"macaddress": f"52:54:00:76:00:{suffix}2"},
            "set-name": "private0",
            "addresses": [ip + "/24"],
            "dhcp4": False,
        }
    return {"version": 2, "ethernets": interfaces}


def cloud_config(role: str, user_public: str, host_private: str, host_public: str) -> dict:
    """Cloud-init input for a disposable guest; no host resources are mounted."""
    config = {
        "hostname": "mdma-" + role,
        "ssh_pwauth": False,
        "ssh_deletekeys": True,
        "ssh_keys": {"ed25519_private": host_private, "ed25519_public": host_public},
        "bootcmd": [["sh", "-ec", "getent group mdmatest || groupadd -g 4242 mdmatest"]],
        "users": [
            {
                "name": "mdmatest",
                "uid": 4242,
                "primary_group": "mdmatest",
                "shell": "/bin/bash",
                "lock_passwd": True,
                "sudo": "ALL=(ALL) NOPASSWD:ALL",
                "ssh_authorized_keys": [user_public],
            }
        ],
        "package_update": True,
        "packages": ["sudo", "openssh-server", "python3-venv", "libimage-exiftool-perl"],
        "write_files": [
            {
                "path": "/etc/mdma-test-disposable",
                "permissions": "0644",
                "content": "Owned mdma acceptance guest: " + role + "\n",
            }
        ],
        "runcmd": [["sh", "-ec", "true"]],
    }
    if role == "nfs-server":
        config["packages"].append("nfs-kernel-server")
    elif role == "nfs-client":
        config["packages"].append("nfs-common")
    else:
        config["runcmd"] = [
            [
                "sh",
                "-ec",
                "\n".join(
                    [
                        "test -f /etc/mdma-test-disposable",
                        "blkid /dev/vdb || mkfs.ext4 -L mdma-destination /dev/vdb",
                        "blkid /dev/vdc || mkfs.ext4 -L mdma-state /dev/vdc",
                        "mkdir -p /srv/mdma-target /home/mdmatest/.local/state",
                        "echo 'LABEL=mdma-destination /srv/mdma-target ext4 defaults 0 2'"
                        " >> /etc/fstab",
                        "echo 'LABEL=mdma-state /home/mdmatest/.local/state ext4 defaults 0 2'"
                        " >> /etc/fstab",
                        "mount /srv/mdma-target",
                        "mount /home/mdmatest/.local/state",
                        "chown mdmatest:mdmatest /srv/mdma-target /home/mdmatest/.local/state",
                    ]
                ),
            ]
        ]
    return config


def prepare_guest(root: Path, role: str, base: Path) -> qemu.GuestRecord:
    directory = root / role
    directory.mkdir(mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    ownership = directory / "owned.json"
    if any(directory.glob("*.qcow2")) and not ownership.exists():
        raise ProvisionError(f"unowned disk in {directory}; refusing to overwrite or adopt")
    if not ownership.exists():
        ownership.write_text(json.dumps({"role": role, "image_sha512": IMAGE_SHA512}) + "\n")
    owner = json.loads(ownership.read_text())
    if owner != {"role": role, "image_sha512": IMAGE_SHA512}:
        raise ProvisionError(f"ownership or image mismatch in {directory}")
    key(root / "id_ed25519")
    key(directory / "ssh_host_ed25519_key")
    os_disk = directory / "os.qcow2"
    if not os_disk.exists():
        run(["qemu-img", "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base), str(os_disk)])
        run(["qemu-img", "resize", str(os_disk), "12G"])
    disks = [str(os_disk)]
    if role == "powerloss":
        for name in ("destination", "state"):
            disk = directory / (name + ".qcow2")
            if not disk.exists():
                run(["qemu-img", "create", "-f", "qcow2", str(disk), "4G"])
            disks.append(str(disk))
        (directory / "source").mkdir(exist_ok=True)
    seed = directory / "seed.iso"
    if not seed.exists():
        user_data = cloud_config(
            role,
            (root / "id_ed25519.pub").read_text(),
            (directory / "ssh_host_ed25519_key").read_text(),
            (directory / "ssh_host_ed25519_key.pub").read_text(),
        )
        (directory / "user-data").write_text("#cloud-config\n" + json.dumps(user_data))
        os.chmod(directory / "user-data", 0o600)
        (directory / "meta-data").write_text(json.dumps({"instance-id": "mdma-" + role}))
        (directory / "network-config").write_text(json.dumps(network_config(role)))
        run(
            [
                "genisoimage",
                "-quiet",
                "-output",
                str(seed),
                "-volid",
                "cidata",
                "-joliet",
                "-rock",
                str(directory / "user-data"),
                str(directory / "meta-data"),
                str(directory / "network-config"),
            ]
        )
        os.chmod(seed, 0o600)
    host_public = (directory / "ssh_host_ed25519_key.pub").read_text().strip()
    (directory / "known_hosts").write_text(f"[127.0.0.1]:{PORTS[role]} {host_public}\n")
    return qemu.GuestRecord(
        name=role,
        qmp_socket=str(directory / "qmp.sock"),
        disks=disks,
        management_forward=("127.0.0.1", PORTS[role]),
        private_endpoint=(
            ("listen:" if role == "nfs-server" else "connect:") + f"127.0.0.1:{PRIVATE_PORT}"
        )
        if role != "powerloss"
        else "",
    )


def ssh(root: Path, role: str, command: str, *, timeout: float = 60, check=True):
    result = subprocess.run(
        [
            "ssh",
            "-p",
            str(PORTS[role]),
            "-i",
            str(root / "id_ed25519"),
            "-o",
            f"UserKnownHostsFile={root / role / 'known_hosts'}",
            "-o",
            "GlobalKnownHostsFile=/dev/null",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            "mdmatest@127.0.0.1",
            "--",
            "set -eu; " + command,
        ],
        timeout=timeout,
        check=False,
        capture_output=True,
        text=True,
    )
    if check and result.returncode:
        raise ProvisionError(f"{role}: command failed: {result.stderr.strip()[-600:]}")
    return result


def wait_ready(root: Path, role: str, timeout=900) -> None:
    deadline = time.monotonic() + timeout
    next_log = 0.0
    while time.monotonic() < deadline:
        result = ssh(root, role, "cloud-init status --format json", check=False)
        if result.returncode in (0, 2) and result.stdout.strip():
            state = json.loads(result.stdout)
            if state.get("status") == "done":
                if state.get("errors") or state.get("recoverable_errors"):
                    raise ProvisionError(f"{role}: cloud-init reported errors: {state}")
                print(f"{role}: cloud-init ready", flush=True)
                return
            if state.get("status") == "error":
                raise ProvisionError(f"{role}: cloud-init failed: {state}")
        if time.monotonic() >= next_log:
            print(f"{role}: waiting for SSH/cloud-init", flush=True)
            next_log = time.monotonic() + 20
        time.sleep(3)
    raise ProvisionError(f"{role}: SSH/cloud-init readiness timed out; guest and logs retained")


def copy_file(root: Path, role: str, source: Path, remote: str) -> None:
    with source.open("rb") as stream:
        result = subprocess.run(
            [
                "ssh",
                "-p",
                str(PORTS[role]),
                "-i",
                str(root / "id_ed25519"),
                "-o",
                f"UserKnownHostsFile={root / role / 'known_hosts'}",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "BatchMode=yes",
                "mdmatest@127.0.0.1",
                "--",
                f"cat > {shlex.quote(remote)}",
            ],
            stdin=stream,
            capture_output=True,
            timeout=120,
        )
    if result.returncode:
        raise ProvisionError(f"copy to {role} failed: {result.stderr.decode()}")


def provision(root: Path) -> None:
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    for binary in ("qemu-img", "genisoimage", "ssh", "ssh-keygen"):
        if not shutil.which(binary):
            raise ProvisionError(f"missing {binary}; rebuild the controller tools image")
    base = image(root)
    handles = []
    # Record the dependent restart BEFORE replacing the server. A failed or
    # interrupted run must leave enough state for the next run to reconnect.
    reconnect_pending = root / "nfs-client-reconnect.pending"
    try:
        for role in NAMES:
            existing = qemu.load_manifest(role, str(root))
            was_running = bool(existing and existing.pid and qemu._pid_alive(existing.pid))
            if role == "nfs-server" and not was_running:
                reconnect_pending.touch()
            if (
                role == "nfs-client" and reconnect_pending.exists()
                and existing and existing.pid and qemu._pid_alive(existing.pid)
            ):
                # The socket netdev cannot reconnect to a replaced server.
                # Reboot the dependent client with the SAME persistent disks.
                client = qemu.reattach(role, state_root=str(root))
                stopped = qemu.abrupt_stop(client.pid, guest=client.guest)
                if not stopped["exit_observed"]:
                    raise ProvisionError("nfs-client: exit unproven; guest retained")
                client.release_locks()
                print("nfs-client: restarting private connection after server restart", flush=True)
            if existing and existing.pid and qemu._pid_alive(existing.pid):
                handle = qemu.reattach(role, state_root=str(root))
                print(f"{role}: reusing owned running guest", flush=True)
            elif existing and existing.argv:
                handle = qemu.relaunch(role, state_root=str(root))
                print(f"{role}: restarted persistent guest", flush=True)
            else:
                guest = prepare_guest(root, role, base)
                argv = qemu.build_qemu_argv(guest, memory_mb=1536)
                # Match cloud-init interfaces by deterministic per-guest MACs.
                for index, value in enumerate(argv):
                    if value == "virtio-net-pci,netdev=mgmt":
                        mac = network_config(role)["ethernets"]["mgmt0"]["match"]["macaddress"]
                        argv[index] += ",mac=" + mac
                    elif value == "virtio-net-pci,netdev=private":
                        mac = network_config(role)["ethernets"]["private0"]["match"]["macaddress"]
                        argv[index] += ",mac=" + mac
                argv += ["-cdrom", str(root / role / "seed.iso")]
                argv += ["-serial", f"file:{root / role / 'console.log'}"]
                handle = qemu.launch(guest, state_root=str(root), qemu_argv=argv)
                print(f"{role}: KVM guest started", flush=True)
            handles.append(handle)
            if role == "nfs-client":
                reconnect_pending.unlink(missing_ok=True)
        for role in NAMES:
            wait_ready(root, role)
        for role in ("nfs-server", "nfs-client"):
            script = (
                WORKSPACE
                / "infra/vm"
                / ("provision-server.sh" if role == "nfs-server" else "provision-client.sh")
            )
            copy_file(root, role, script, "/home/mdmatest/" + script.name)
        # The guest-to-guest SSH key is generated for this environment only.
        copy_file(root, "nfs-client", root / "id_ed25519", "/home/mdmatest/.ssh/id_ed25519")
        public = (root / "nfs-server/ssh_host_ed25519_key.pub").read_text().strip()
        command = (
            "chmod 600 ~/.ssh/id_ed25519; "
            "printf '%s\\n' " + shlex.quote(SERVER_IP + " " + public) + " > ~/.ssh/known_hosts"
        )
        ssh(root, "nfs-client", command)
        ssh(
            root,
            "nfs-server",
            f"sudo -n sh ~/provision-server.sh {ARCHIVE} 192.168.76.0/24 mdmatest 4242 4242",
            timeout=300,
        )
        mounted = ssh(root, "nfs-client", f"mountpoint -q {MOUNT}", check=False)
        if mounted.returncode:
            ssh(
                root,
                "nfs-client",
                f"sudo -n sh ~/provision-client.sh {SERVER_IP} "
                f"{ARCHIVE} {MOUNT} mdmatest 4242 4242",
                timeout=300,
            )
        # fstab makes the same export survive client restart.
        fstab = f"{SERVER_IP}:{ARCHIVE} {MOUNT} nfs4 vers=4.2,hard,_netdev 0 0"
        ssh(
            root,
            "nfs-client",
            "grep -q " + shlex.quote(fstab) + " /etc/fstab || "
            "printf '%s\\n' " + shlex.quote(fstab) + " | sudo -n tee -a /etc/fstab >/dev/null",
        )
        wheel_dir = root / "package"
        wheel_dir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="build-", dir=wheel_dir) as build_dir:
            run(
                [
                    str(WORKSPACE / ".venv/bin/python"),
                    "-m",
                    "build",
                    "--wheel",
                    "--outdir",
                    build_dir,
                    str(WORKSPACE),
                ],
                stdout=subprocess.DEVNULL,
            )
            wheels = list(Path(build_dir).glob("mdma-*.whl"))
            if len(wheels) != 1:
                raise ProvisionError("expected one current mdma wheel from the package build")
            wheel = wheel_dir / wheels[0].name
            shutil.copyfile(wheels[0], wheel)
        for role in ("nfs-client", "powerloss"):
            copy_file(root, role, wheel, "/home/mdmatest/mdma.whl")
            # pip requires a valid wheel filename, not the transfer alias.
            ssh(
                root,
                role,
                f"mv ~/mdma.whl ~/{wheel.name}; python3 -m venv ~/venv; "
                f"~/venv/bin/python -m pip install --force-reinstall ~/{wheel.name}",
                timeout=300,
            )
        nfs_config = (
            'version = 1\n[profiles.nfs.target]\nkind = "nfs"\n'
            f'root = "{MOUNT}"\nhost = "{SERVER_IP}"\n'
            f'export = "{SERVER_IP}:{ARCHIVE}"\nserver_root = "{ARCHIVE}"\n'
        )
        ssh(root, "nfs-client", "printf '%s' " + shlex.quote(nfs_config) + " > ~/nfs.toml")
        print("nfs-client: initializing target (allowing NFSv4 restart grace period)", flush=True)
        ssh(
            root,
            "nfs-client",
            "~/venv/bin/mdma init-target --profile nfs --config ~/nfs.toml --json",
            # After server/client restart, NFSv4 recovery may withhold writes
            # during its grace period even though SSH and the mount are ready.
            timeout=300,
        )
        ssh(
            root,
            "powerloss",
            "~/venv/bin/mdma init-target /srv/mdma-target --json; "
            "test -f /srv/mdma-target/preserved.txt || "
            "printf 'pre-existing archive evidence' > /srv/mdma-target/preserved.txt",
        )
        power_config = (
            'version = 1\n[profiles.powerloss.target]\nkind = "local"\nroot = "/srv/mdma-target"\n'
        )
        ssh(
            root,
            "powerloss",
            "mkdir -p ~/.config/mdma; printf '%s' "
            + shlex.quote(power_config)
            + " > ~/.config/mdma/config.toml",
        )
        mode = os.environ.get("TEST_CONTROLLER", "host")

        def guest(role, **kwargs):
            return vmenv.Guest(
                role="server" if role == "nfs-server" else "client",
                host="127.0.0.1",
                port=PORTS[role],
                user="mdmatest",
                key=str(root / "id_ed25519"),
                known_hosts=str(root / role / "known_hosts"),
                **kwargs,
            )

        server = guest(
            "nfs-server",
            archive=ARCHIVE,
            nfs_host=SERVER_IP,
            qmp_socket=str(root / "nfs-server/qmp.sock"),
        )
        vmenv.write_environment_manifest(
            str(root / "nfs-environment.json"),
            server=server,
            client=guest("nfs-client", mount=MOUNT),
            controller_mode=mode,
        )
        vmenv.write_environment_manifest(
            str(root / "powerloss-environment.json"),
            server=server,
            client=guest("powerloss", mount="/srv/mdma-target"),
            controller_mode=mode,
        )
        paths = powerloss.layout(str(root))
        powerloss.write_layout_manifest(
            paths,
            handles[-1].guest,
            {
                "filesystem": "ext4",
                "disk_format": "qcow2",
                "cache": "none",
                "image_url": IMAGE_URL,
                "image_sha512": IMAGE_SHA512,
            },
        )
        evidence = {
            "image_url": IMAGE_URL,
            "image_sha512": IMAGE_SHA512,
            "wheel_sha512": digest(wheel),
            "revision": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=WORKSPACE, text=True
            ).strip(),
            "guests": {},
        }
        for role in NAMES:
            mount = (
                ARCHIVE
                if role == "nfs-server"
                else MOUNT
                if role == "nfs-client"
                else "/srv/mdma-target"
            )
            state_mount = (
                "findmnt -n -T /home/mdmatest/.local/state -o SOURCE,FSTYPE,OPTIONS; "
                if role == "powerloss"
                else ""
            )
            evidence["guests"][role] = ssh(
                root,
                role,
                "uname -r; findmnt -n -o SOURCE,FSTYPE /; dpkg-query -W "
                "cloud-init openssh-server python3-venv; id -u; id -g; "
                f"findmnt -n -T {mount} -o SOURCE,FSTYPE,OPTIONS; "
                + state_mount
                + "sync -f /home/mdmatest",
            ).stdout
        (root / "provision-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
        print(f"VM manifests ready under {root}", flush=True)
    finally:
        # Idle QEMU retains its own disk writer locks. Active suite controllers
        # reattach the owned guests and hold the additional controller locks.
        for handle in handles:
            handle.release_locks()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("provision", "stop"))
    parser.add_argument("--state", default=qemu.STATE_ROOT)
    args = parser.parse_args(argv)
    root = Path(args.state).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with qemu.DiskLock(str(root / "environment-provision")):
        if args.command == "provision":
            provision(root)
        else:
            for role in reversed(NAMES):
                record = qemu.load_manifest(role, str(root))
                if not record or not record.pid or not qemu._pid_alive(record.pid):
                    continue
                handle = qemu.reattach(role, state_root=str(root))
                result = qemu.stop_guest(handle, state_root=str(root))
                print(role + ": " + result["detail"])
                if not result["exit_observed"]:
                    raise ProvisionError(f"{role}: guest retained; exit unproven")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
