"""Run a command on the fnOS NAS over SSH (password auth from env)."""
from __future__ import annotations

import os
import sys

import paramiko

HOST = os.environ.get("NAS_HOST", "192.168.10.4")
PORT = int(os.environ.get("NAS_PORT", "821"))
USER = os.environ.get("NAS_USER", "hhy")
PASSWORD = os.environ.get("NAS_PASS", "")


def run(cmd: str, timeout: int = 120) -> tuple[int, str, str]:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, port=PORT, username=USER, password=PASSWORD,
                   timeout=20, banner_timeout=20, auth_timeout=20)
    try:
        _, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        return stdout.channel.recv_exit_status(), out, err
    finally:
        client.close()


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "uname -a; id"
    code, out, err = run(cmd)
    sys.stdout.write(out)
    if err.strip():
        sys.stderr.write(err)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
