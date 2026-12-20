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


def ensure_tls() -> tuple[str, str]:
    """Create a self-signed certificate (kept locally, never committed).

    Browsers only expose the microphone on secure origins, so the NAS serves
    the App over HTTPS on 8098 as well. The certificate is reused once made.
    """
    tls = os.path.join(LOCAL, "tls")
    os.makedirs(tls, exist_ok=True)
    cert_path = os.path.join(tls, "cert.pem")
    key_path = os.path.join(tls, "key.pem")
    if os.path.isfile(cert_path) and os.path.isfile(key_path):
        return cert_path, key_path
    import datetime
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "good_sleep NAS"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "good_sleep"),
    ])
    san = x509.SubjectAlternativeName([
        x509.DNSName("localhost"),
        x509.DNSName("nas.local"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.IPAddress(ipaddress.ip_address(HOST)),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(san, critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    with open(key_path, "wb") as fh:
        fh.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption()))
    with open(cert_path, "wb") as fh:
        fh.write(cert.public_bytes(serialization.Encoding.PEM))
    print("generated self-signed TLS certificate for %s (valid 10 years)" % HOST)
    return cert_path, key_path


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
        for d in (REMOTE, REMOTE + "/sleepaudio", REMOTE + "/sleepaudio/appui", REMOTE + "/tls"):
            try:
                sftp.stat(d)
            except IOError:
                sftp.mkdir(d)
        cert_path, key_path = ensure_tls()
        for local_name, remote_name in ((cert_path, "cert.pem"), (key_path, "key.pem")):
            sftp.put(local_name, posixpath.join(REMOTE, "tls", remote_name))
            print(f"uploaded tls/{remote_name}")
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
