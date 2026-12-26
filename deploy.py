"""Deploy VelTon through the local OpenSSH client."""

import argparse
import hashlib
import ipaddress
import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent

EXCLUDE_DIRS = {"__pycache__", "venv", ".git", "logs", ".ssh", ".idea", ".vscode"}
EXCLUDE_FILES = {".env", "velton.db"}
EXCLUDE_EXTS = {".pyc", ".pyo"}


def should_exclude(tarinfo):
    parts = Path(tarinfo.name).parts
    if any(part in EXCLUDE_DIRS for part in parts):
        return None
    name = Path(tarinfo.name).name
    if not (tarinfo.isfile() or tarinfo.isdir()):
        return None
    if name.startswith(("id_ed25519", "id_rsa", "id_ecdsa")) or name.endswith(".ppk"):
        return None
    if name in EXCLUDE_FILES or name.startswith(".env") or name.endswith((".db", ".db-wal", ".db-shm", ".pem", ".key", ".sqlite3", ".log")):
        return None
    if any(tarinfo.name.endswith(ext) for ext in EXCLUDE_EXTS):
        return None
    return tarinfo


def target(value):
    user, sep, host = value.strip().rpartition("@")
    if "%" in host:
        raise ValueError("Use an SSH config alias for scoped IPv6 addresses")
    if sep and not re.fullmatch(r"[a-zA-Z0-9_][\w.-]*", user):
        raise ValueError("Invalid SSH user")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", host):
            raise ValueError("Invalid SSH host or alias") from None
    else:
        user = user or "root"
    return f"{user}@{host}" if user else host


def ssh_args(port, key):
    args = [
        "ssh", "-T", "-a", "-o", "PreferredAuthentications=publickey",
        "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
        "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=20",
        "-o", "ConnectionAttempts=3",
        "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=6",
    ]
    if port:
        if not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise ValueError("Invalid SSH port")
        args += ["-p", str(int(port))]
    if key:
        args += ["-o", "IdentitiesOnly=yes", "-i", Path(key).expanduser().as_posix()]
    return args


def connection(server, port, jump, key, jump_key, jump_port):
    args = ssh_args(port, key)
    if jump and jump.lower() not in {"none", "-", "off"}:
        proxy = ssh_args(jump_port, jump_key) + ["-W", "[%h]:%p", target(jump)]
        # OpenSSH expands percent tokens and executes ProxyCommand via a shell.
        if jump_key and re.search(r'[%$"`!&|<>^\r\n]', proxy[proxy.index("-i") + 1]):
            raise ValueError("Use an SSH config alias for this jump key path")
        command = subprocess.list2cmdline(proxy) if os.name == "nt" else shlex.join(proxy)
        args += ["-o", "ProxyCommand=" + command]
    return args + [target(server)]


def remote_command(digest, check):
    script = f"""set -eu
archive=$(mktemp /tmp/velton.XXXXXXXXXX)
trap 'rm -f -- "$archive"' EXIT
echo VELTON_RECEIVING >&2
cat > "$archive"
echo "{digest}  $archive" | sha256sum -c - >/dev/null
echo VELTON_VERIFIED >&2
"""
    if not check:
        release = (ROOT_DIR / "deploy/release.sh").read_text(encoding="utf-8")
        # Keep release.sh's EXIT trap separate from archive cleanup.
        script += "(\n" + release.replace("__ARCHIVE__", '"$archive"') + "\n)\n"
    return "bash -c " + shlex.quote(script)


def ssh_failure(stderr, *, timeout=False, releasing=False):
    """Classify OpenSSH errors without printing paths, addresses or remote output."""
    log = (stderr or b"").lower()
    if b"velton_verified" in log:
        if releasing:
            return "SSH прерван после проверки архива. Проверьте состояние релиза перед повтором."
        return "Архив проверен, но SSH прерван до подтверждения завершения."
    if b"velton_receiving" in log:
        return "SSH прерван во время передачи или проверки архива. Подтверждение не получено."
    if b"host key verification failed" in log or b"host identification has changed" in log:
        return "SSH отклонил ключ хоста. Сверьте отпечатки обоих серверов с провайдером."
    if b"permission denied" in log or b"agent refused operation" in log:
        return "SSH отклонил авторизацию. Проверьте пользователя, ключи и ssh-agent для обоих серверов."
    if b"could not resolve hostname" in log:
        return "SSH не удалось определить адрес. Проверьте имена хостов и настройки DNS."
    if b"stdio forwarding failed" in log or b"administratively prohibited" in log:
        return "SSH не удалось открыть соединение через Jump Host. Проверьте доступность порта назначения."
    if b"connection refused" in log:
        return "SSH-соединение отклонено. Проверьте порт и доступность SSH."
    if timeout or b"timed out" in log or b"timeout" in log:
        return "SSH не ответил вовремя. Проверьте доступность серверов и сети."
    if any(s in log for s in (b"broken pipe", b"connection reset", b"connection closed")):
        return "SSH-соединение оборвалось. Проверьте сеть и доступность Jump Host."
    return "SSH завершился с кодом 255. Проверьте подключение через deploy_to_server.bat --check-ssh."


def main():
    if (ROOT_DIR / ".env").is_file():
        try:
            from dotenv import load_dotenv
        except ImportError:
            print("Install python-dotenv to load local deployment settings.")
            return 1
        load_dotenv(ROOT_DIR / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", nargs="?", default=os.getenv("DEPLOY_SERVER"))
    parser.add_argument("port", nargs="?", default=os.getenv("DEPLOY_PORT"))
    parser.add_argument("jump", nargs="?", default=os.getenv("DEPLOY_JUMP") or os.getenv("VELTON_JUMP"))
    parser.add_argument("--port", dest="port_override")
    parser.add_argument("--jump", dest="jump_override")
    parser.add_argument("--key", default=os.getenv("DEPLOY_KEY"))
    parser.add_argument("--jump-key", default=os.getenv("DEPLOY_JUMP_KEY"))
    parser.add_argument("--jump-port", default=os.getenv("DEPLOY_JUMP_PORT"))
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--check", action="store_true", help="Verify transfer without releasing")
    checks.add_argument("--check-ssh", action="store_true", help="Run true over SSH without uploading")
    args = parser.parse_args()
    releasing = not (args.check or args.check_ssh)
    try:
        server = args.server or input("SSH host or alias: ").strip()
        ssh = connection(
            server, args.port_override or args.port, args.jump_override or args.jump,
            args.key, args.jump_key, args.jump_port,
        )
        if args.check_ssh:
            subprocess.run(
                ssh + ["true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=120, check=True,
            )
            print("SSH OK. No files uploaded.")
            return 0
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive, mode="w:gz") as tar:
                for item in ("bot", "web", "requirements.txt", "run_web.py"):
                    tar.add(ROOT_DIR / item, arcname=item, filter=should_exclude)
            archive.seek(0)
            digest = hashlib.sha256()
            for chunk in iter(lambda: archive.read(1024 * 1024), b""):
                digest.update(chunk)
            archive.seek(0)
            print("Checking upload..." if args.check else "Deploying bot and web...", flush=True)
            subprocess.run(
                ssh + [remote_command(digest.hexdigest(), args.check)],
                stdin=archive, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                timeout=120 if args.check else 600, check=True,
            )
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 255:
            print(ssh_failure(exc.stderr, releasing=releasing))
        else:
            print(f"Remote command failed (exit {exc.returncode}). Check server logs.")
        return 1
    except subprocess.TimeoutExpired as exc:
        print(ssh_failure(exc.stderr, timeout=True, releasing=releasing))
        return 1
    except (OSError, EOFError, ValueError) as exc:
        print(f"Deployment failed ({type(exc).__name__}). Check OpenSSH, files and settings.")
        return 1
    print("Upload and SHA-256 verified." if args.check else "Release completed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
