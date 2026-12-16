"""VelTon VPN — Project Deployer.

Packages updated bot & web files and deploys them to the VPS.

The master host is not reachable directly from the outside, so the deploy
goes through the RU entry host as an SSH jump.  Paramiko is used instead of
the system scp/ssh because it handles the jump + password flow reliably on
Windows (including when the local machine is itself connected through the
VPN and its public IP equals the master IP).
"""

import getpass
import os
import sys
import tarfile
import tempfile
import shlex
import secrets
import time
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

try:
    import logging

    import paramiko

    # Paramiko's own transport logger is noisy on flaky jump connections;
    # the script reports its own retries/errors.
    logging.getLogger("paramiko").setLevel(logging.CRITICAL)
except ImportError:  # handled in main() with a friendly message
    paramiko = None

ROOT_DIR = Path(__file__).resolve().parent

EXCLUDE_DIRS = {"__pycache__", "venv", ".git", "logs", ".idea", ".vscode"}
EXCLUDE_FILES = {".env", "velton.db"}
EXCLUDE_EXTS = {".pyc", ".pyo"}

REMOTE_ARCHIVE = f"/tmp/velton-{secrets.token_hex(12)}.tar.gz"


def should_exclude(tarinfo):
    parts = Path(tarinfo.name).parts
    if any(part in EXCLUDE_DIRS for part in parts):
        return None
    name = Path(tarinfo.name).name
    if name in EXCLUDE_FILES or name.startswith(".env") or name.endswith((".db", ".db-wal", ".db-shm", ".pem", ".key", ".sqlite3", ".log")):
        return None
    if any(tarinfo.name.endswith(ext) for ext in EXCLUDE_EXTS):
        return None
    return tarinfo


def parse_target(value, default_user="root"):
    value = value.strip()
    if not value:
        return default_user, ""
    if "@" in value:
        user, host = value.split("@", 1)
        return user or default_user, host
    return default_user, value


def connect(host, port, user, password, sock=None, attempts=4, label=""):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(
                host,
                port=port,
                username=user,
                password=password,
                sock=sock,
                look_for_keys=False,
                allow_agent=False,
                timeout=20,
                banner_timeout=30,
                auth_timeout=30,
            )
            print(f"   ✓ {label or host}: подключено (попытка {attempt})")
            return client
        except Exception as exc:
            last = exc
            print(f"   … {label or host}: попытка {attempt}/{attempts} — {type(exc).__name__}: {exc}")
            if attempt < attempts:
                time.sleep(2)
    raise RuntimeError(f"не удалось подключиться к {label or host}: {last}")


def open_jump_channel(jump_client, host, port):
    last = None
    for attempt in range(1, 5):
        try:
            return jump_client.get_transport().open_channel(
                "direct-tcpip", (host, port), ("127.0.0.1", 0), timeout=15
            )
        except Exception as exc:
            last = exc
            print(f"   … туннель к {host}:{port}: попытка {attempt}/4 — {type(exc).__name__}: {exc}")
            time.sleep(2)
    raise RuntimeError(f"не удалось открыть SSH-туннель к {host}:{port}: {last}")


def stream_command(client, command, timeout=600):
    stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
    out_chunks = []
    while True:
        line = stdout.readline()
        if not line:
            break
        text = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else line
        out_chunks.append(text)
        print(text, end="", flush=True)
    err = stderr.read()
    if isinstance(err, (bytes, bytearray)):
        err = err.decode("utf-8", "replace")
    if err.strip():
        print(err, end="", flush=True)
    code = stdout.channel.recv_exit_status()
    return code, "".join(out_chunks) + err


def pause(message="\nНажмите Enter для выхода..."):
    """Do not block when the script is run non-interactively (CI / tests)."""
    if os.environ.get("VELTON_NO_PAUSE"):
        return
    if sys.stdin.isatty():
        try:
            input(message)
        except EOFError:
            pass


def build_archive():
    with tempfile.NamedTemporaryFile(prefix="velton-", suffix=".tar.gz", delete=False) as tmp:
        archive_path = Path(tmp.name)
    print(f"📦 [1/3] Создание архива проекта ({archive_path.name})...")

    packed_count = 0
    with tarfile.open(archive_path, "w:gz") as tar:
        for item in ["bot", "web", "requirements.txt", "run_web.py"]:
            item_path = ROOT_DIR / item
            if item_path.exists():
                print(f"   + Упаковка {item}...")
                tar.add(item_path, arcname=item, filter=should_exclude)
                packed_count += 1

    size_kb = archive_path.stat().st_size / 1024
    print(f"   Готово! Упаковано компонентов: {packed_count}, размер архива: {size_kb:.1f} KB")
    return archive_path


def main():
    # Windows console may still be cp1251 even when the .bat sets chcp 65001.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    print("=" * 65)
    print(" 🚀 Деплой VelTon VPN бота и веб-сайта на сервер")
    print("=" * 65)

    args = [a for a in sys.argv[1:] if a != "--check"]
    check_mode = "--check" in sys.argv[1:]

    server = args[0] if len(args) > 0 else os.environ.get("DEPLOY_SERVER", "").strip()
    port = args[1] if len(args) > 1 else (os.environ.get("DEPLOY_PORT", "").strip() or "22")
    jump = args[2] if len(args) > 2 else (
        os.environ.get("DEPLOY_JUMP", "").strip()
        or os.environ.get("VELTON_JUMP", "").strip()
    )
    if jump.strip().lower() in {"", "none", "-", "off"}:
        jump = ""

    if not server:
        server = input("Введите адрес сервера (например root@your-server-ip): ").strip()
        if not server:
            print("❌ Адрес сервера не указан (задайте DEPLOY_SERVER в .env или передайте аргументом).")
            pause()
            sys.exit(1)

    if "@" not in server:
        server = f"root@{server}"

    server_user, server_host = parse_target(server)
    jump_user, jump_host = parse_target(jump) if jump else ("", "")

    jump_note = f", jump: {jump}" if jump else ", без jump-хоста"
    mode_note = " [ПРОВЕРКА, без перезапуска]" if check_mode else ""
    print(f"\n📡 Параметры подключения: {server} (порт: {port}{jump_note}){mode_note}")

    if paramiko is None:
        print("\n❌ Не установлен модуль paramiko.")
        print("   Выполните в этом же Python: pip install paramiko")
        pause()
        sys.exit(1)

    archive_path = build_archive()

    # ── Пароли ────────────────────────────────────────────────────────────
    jump_password = os.environ.get("VELTON_JUMP_PASSWORD", "")
    master_password = os.environ.get("VELTON_MASTER_PASSWORD", "")

    if jump and not jump_password:
        jump_password = getpass.getpass(f"Пароль {jump} (jump-хост): ")
    if not master_password:
        hint = " [Enter = как у jump]" if jump else ""
        master_password = getpass.getpass(f"Пароль {server}{hint}: ")
        if not master_password and jump:
            master_password = jump_password

    if not master_password:
        print("\n❌ Пароль не введён.")
        pause()
        sys.exit(1)

    jump_client = None
    master_client = None
    try:
        # ── Подключение ──────────────────────────────────────────────────
        print("\n🔌 Подключение...")
        if jump:
            jump_client = connect(jump_host, 22, jump_user, jump_password, label=f"jump {jump}")
            channel = open_jump_channel(jump_client, server_host, int(port))
            master_client = connect(
                server_host, int(port), server_user, master_password,
                sock=channel, label=f"master {server}",
            )
        else:
            master_client = connect(
                server_host, int(port), server_user, master_password,
                label=f"master {server}",
            )

        # ── Загрузка ─────────────────────────────────────────────────────
        print(f"\n📤 [2/3] Загрузка архива на сервер {server}...")
        sftp = master_client.open_sftp()
        try:
            sftp.put(str(archive_path), REMOTE_ARCHIVE)
        finally:
            sftp.close()
        print(f"   ✓ Загружено {archive_path.stat().st_size / 1024:.1f} KB в {REMOTE_ARCHIVE}")

        if check_mode:
            print("\n🔎 Режим проверки: проверяю файл на сервере, сервисы не трогаю...")
            code, _ = stream_command(
                master_client,
                f"ls -l {REMOTE_ARCHIVE} && sha256sum {REMOTE_ARCHIVE} && rm -f {REMOTE_ARCHIVE} && echo CHECK_OK",
                timeout=60,
            )
            if code != 0:
                raise RuntimeError(f"проверка на сервере завершилась с кодом {code}")
            print("\n✅ Проверка деплоя успешна: SSH-туннель и загрузка работают.")
            return

        # ── Распаковка и перезапуск ──────────────────────────────────────
        print(f"\n⚙️ [3/3] Распаковка, очистка кэша bytecode и перезапуск сервисов...")

        release = (ROOT_DIR / "deploy/release.sh").read_text(encoding="utf-8")
        remote_script = "bash -c " + shlex.quote(release.replace("__ARCHIVE__", REMOTE_ARCHIVE))
        code, _ = stream_command(master_client, remote_script, timeout=600)

        if code == 0:
            print("\n" + "=" * 65)
            print(" ✅ ДЕПЛОЙ УСПЕШНО ЗАВЕРШЕН!")
            print("    - Все файлы обновлены с перезаписью (--overwrite)")
            print("    - Старый кэш Python (__pycache__) очищен")
            print("    - Бот (velton-bot) и веб-сайт (velton-web) перезапущены")
            print("    - Marzban/Xray проверен (при необходимости поднят)")
            print("=" * 65)
        else:
            print(f"\n⚠️ Скрипт на сервере завершился с кодом {code}.")
            raise RuntimeError("Релиз не выполнен, проверьте журнал отката")
    except Exception as exc:
        print(f"\n❌ Ошибка деплоя: {type(exc).__name__}: {exc}")
        print("   Проверьте, что jump-хост (если используется) и сервер доступны, а пароли верны.")
        print("   Быстрая проверка: python deploy.py user@server-ip 22 user@jump-ip --check")
        raise SystemExit(1) from exc
    finally:
        if archive_path.exists():
            archive_path.unlink()
        for client in (master_client, jump_client):
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

    pause("\nНажмите Enter для завершения...")


if __name__ == "__main__":
    main()
