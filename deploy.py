"""VelTon VPN — Project Deployer.

Packages updated bot & web files and deploys them to the VPS via SCP/SSH.
"""

import os
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent

EXCLUDE_DIRS = {"__pycache__", "venv", ".git", "logs", ".idea", ".vscode"}
EXCLUDE_FILES = {".env", "velton.db"}
EXCLUDE_EXTS = {".pyc", ".pyo"}


def should_exclude(tarinfo):
    parts = Path(tarinfo.name).parts
    if any(part in EXCLUDE_DIRS for part in parts):
        return None
    name = Path(tarinfo.name).name
    if name in EXCLUDE_FILES:
        return None
    if any(tarinfo.name.endswith(ext) for ext in EXCLUDE_EXTS):
        return None
    return tarinfo


def main():
    print("=" * 65)
    print(" 🚀 Деплой VelTon VPN бота и веб-сайта на сервер")
    print("=" * 65)

    server = sys.argv[1] if len(sys.argv) > 1 else ""
    port = sys.argv[2] if len(sys.argv) > 2 else "48192"

    if not server:
        default_server = "root@your-server-ip"
        user_input = input(f"Введите адрес сервера [{default_server}]: ").strip()
        server = user_input if user_input else default_server

    if "@" not in server:
        server = f"root@{server}"

    archive_path = ROOT_DIR / "velton_deploy.tar.gz"

    print(f"\n📡 Параметры подключения: {server} (порт: {port})")
    print(f"📦 [1/3] Создание архива проекта ({archive_path.name})...")
    if archive_path.exists():
        archive_path.unlink()

    packed_count = 0
    with tarfile.open(archive_path, "w:gz") as tar:
        for item in ["bot", "web", "requirements.txt", "run_web.py"]:
            item_path = ROOT_DIR / item
            if item_path.exists():
                print(f"   + Упаковка {item}...")
                tar.add(item_path, arcname=item, filter=should_exclude)
                packed_count += 1

    archive_size_kb = archive_path.stat().st_size / 1024
    print(f"   Готово! Упаковано компонентов: {packed_count}, размер архива: {archive_size_kb:.1f} KB")

    print(f"\n📤 [2/3] Загрузка архива на сервер {server}...")
    print("   (Если появится запрос, введите SSH-пароль root)")

    scp_cmd = ["scp", "-P", str(port), str(archive_path), f"{server}:/tmp/velton_deploy.tar.gz"]
    scp_res = subprocess.run(scp_cmd)

    # Cleanup local archive
    if archive_path.exists():
        archive_path.unlink()

    if scp_res.returncode != 0:
        print("\n❌ Ошибка загрузки архива через SCP.")
        print("   Проверьте правильность IP, пароля или доступность SSH-порта.")
        input("\nНажмите Enter для выхода...")
        sys.exit(1)

    print(f"\n⚙️ [3/3] Распаковка, очистка кэша bytecode и перезапуск сервисов...")

    remote_script = (
        "set -e && "
        "mkdir -p /opt/velton-bot/logs && "
        "mv -f /tmp/velton_deploy.tar.gz /opt/velton-bot/ && "
        "cd /opt/velton-bot && "
        "echo '-> Распаковка архива поверх существующих файлов...' && "
        "tar -xzf velton_deploy.tar.gz --overwrite && "
        "rm -f velton_deploy.tar.gz && "
        "echo '-> Очистка старого кэша Python (__pycache__ / .pyc)...' && "
        "find . -type d -name '__pycache__' -exec rm -rf {} + 2>/dev/null || true && "
        "find . -name '*.pyc' -delete 2>/dev/null || true && "
        "if [ -f .env ]; then "
        "  echo '-> Синхронизация тарифов: удаление устаревших PRICE_* из .env...' && "
        "  sed -i '/^[[:space:]]*PRICE_[A-Z0-9_]*=/d' .env; "
        "fi && "
        "if [ -d 'venv' ]; then "
        "  echo '-> Проверка зависимостей Python...' && "
        "  ./venv/bin/pip install -q -r requirements.txt; "
        "fi && "
        "echo '-> Тестовая проверка импорта модулей...' && "
        "./venv/bin/python -c 'import bot.main; import web.app; print(\"  [OK] Код бота и сайта валиден\")' && "
        "echo '-> Перезапуск velton-bot...' && "
        "systemctl restart velton-bot && "
        "echo '-> Перезапуск velton-web...' && "
        "systemctl restart velton-web && "
        "echo '' && "
        "echo '=== СТАТУС СЕРВИСОВ ===' && "
        "systemctl is-active velton-bot && echo '  velton-bot: ACTIVE' || echo '  velton-bot: FAILED' && "
        "systemctl is-active velton-web && echo '  velton-web: ACTIVE' || echo '  velton-web: FAILED' && "
        "echo '' && "
        "echo '=== ПОСЛЕДНИЕ СТРОКИ СТАТУСА БОТА ===' && "
        "systemctl status velton-bot --no-pager -n 5 && "
        "echo '' && "
        "echo '=== ПОСЛЕДНИЕ СТРОКИ СТАТУСА САЙТА ===' && "
        "systemctl status velton-web --no-pager -n 5"
    )

    ssh_cmd = ["ssh", "-p", str(port), server, remote_script]
    ssh_res = subprocess.run(ssh_cmd)

    if ssh_res.returncode == 0:
        print("\n" + "=" * 65)
        print(" ✅ ДЕПЛОЙ УСПЕШНО ЗАВЕРШЕН!")
        print("    - Все файлы обновлены с перезаписью (--overwrite)")
        print("    - Старый кэш Python (__pycache__) очищен")
        print("    - Бот (velton-bot) и веб-сайт (velton-web) перезапущены")
        print("=" * 65)
    else:
        print(f"\n⚠️ Скрипт на сервере завершился с кодом {ssh_res.returncode}.")
        print("   Проверьте вывод ошибок выше.")

    input("\nНажмите Enter для завершения...")


if __name__ == "__main__":
    main()
