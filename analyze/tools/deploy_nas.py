"""Deploy analyze/ to the fnOS NAS and start the compose project."""
from __future__ import annotations

import os
import posixpath
import sys

import paramiko

HOST = "192.168.10.4"
PORT = 821
USER = "hhy"
PASSWORD = os.environ.get("NAS_PASS", "")
REMOTE = "/vol1/1000/data/docker/docker_compose_home/sleepaudio"
LOCAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def connect() -> paramiko.SSHClient:
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, port=PORT, username=USER, password=PASSWORD,
              timeout=20, banner_timeout=20, auth_timeout=20)
    return c


def main() -> int:
    files = ["Dockerfile", "compose.yaml"]
    for name in sorted(os.listdir(os.path.join(LOCAL, "sleepaudio"))):
        if name.endswith(".py"):
            files.append(f"sleepaudio/{name}")

    client = connect()
    try:
        sftp = client.open_sftp()
        for d in (REMOTE, REMOTE + "/sleepaudio", REMOTE + "/sleepaudio/appui"):
            try:
                sftp.stat(d)
            except IOError:
                sftp.mkdir(d)
        wheels = os.path.join(LOCAL, "wheels")
        if os.path.isdir(wheels):
            try:
                sftp.stat(REMOTE + "/wheels")
            except IOError:
                sftp.mkdir(REMOTE + "/wheels")
            for name in sorted(os.listdir(wheels)):
                if name.endswith(".whl"):
                    sftp.put(os.path.join(wheels, name),
                             posixpath.join(REMOTE, "wheels", name))
                    print(f"uploaded wheels/{name}")
        for rel in files:
            local = os.path.join(LOCAL, rel.replace("/", os.sep))
            remote = posixpath.join(REMOTE, rel)
            sftp.put(local, remote)
            print(f"uploaded {rel}")
        # Static v2 App shell (plain files, no build step).
        appui = os.path.join(LOCAL, "sleepaudio", "appui")
        for name in sorted(os.listdir(appui)):
            local = os.path.join(appui, name)
            if not os.path.isfile(local):
                continue
            remote = posixpath.join(REMOTE, "sleepaudio", "appui", name)
            sftp.put(local, remote)
            print(f"uploaded sleepaudio/appui/{name}")
        sftp.close()

        _, out, err = client.exec_command(
            f"cd {REMOTE} && docker compose up -d --build 2>&1 | tail -25",
            timeout=900)
        print(out.read().decode("utf-8", "replace"))
        code = out.channel.recv_exit_status()
        e = err.read().decode("utf-8", "replace").strip()
        if e:
            print(e, file=sys.stderr)
        return code
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
