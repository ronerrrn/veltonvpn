#!/usr/bin/env bash
set -Eeuo pipefail
umask 022
cd /opt/velton-bot
exec 9>.deploy.lock
flock -n 9
stage=$(mktemp -d .release.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
tar -xzf __ARCHIVE__ -C "$stage"
rm -f __ARCHIVE__
python="$PWD/venv/bin/python"
# Do not alter the previous Python environment during a release.
if ! cmp -s requirements.txt "$stage/requirements.txt"; then
  envdir=$(mktemp -d .venv.XXXXXXXX)
  "$python" -m venv "$PWD/$envdir/venv"
  "$envdir/venv/bin/pip" install -q -r "$stage/requirements.txt"
  ln -s "$envdir/venv" "$stage/venv"
fi
mkdir "$stage/previous"
items=(bot web requirements.txt run_web.py)
if [[ -L "$stage/venv" ]]; then items+=(venv); fi
rollback() {
  trap - ERR
  set +e
  echo 'Ошибка релиза. Восстанавливаю предыдущую версию.'
  for item in "${items[@]}"; do
    if [[ -e "$stage/previous/$item" || -L "$stage/previous/$item" ]]; then
      mv "$item" "$stage/failed-$item" 2>/dev/null
      mv "$stage/previous/$item" "$item" || { trap - EXIT; echo "Проверьте $stage/previous"; exit 2; }
    fi
  done
  systemctl restart velton-web velton-bot && check || echo 'Проверьте сервисы вручную!'
  exit 1
}
check() {
  for i in {1..15}; do
    if systemctl is-active --quiet velton-web && systemctl is-active --quiet velton-bot &&
       curl -fsS --max-time 3 "http://127.0.0.1:$port/healthz" | grep -q '"ok":true'; then
      sleep 3
      systemctl is-active --quiet velton-web && systemctl is-active --quiet velton-bot &&
        curl -fsS --max-time 3 "http://127.0.0.1:$port/healthz" | grep -q '"ok":true' && return 0
    fi
    sleep 2
  done
  return 1
}
port=$("$python" -c 'from bot.config import settings; print(settings.web_port)')
mkdir -p logs
trap rollback ERR
for item in "${items[@]}"; do
  mv "$item" "$stage/previous/$item"
  mv "$stage/$item" "$item"
done
"$python" -c 'import asyncio, bot.main, web.app; asyncio.run(bot.main.init_db())'
if docker ps -a --format '{{.Names}}' | grep -qx marzban-app; then docker start marzban-app; fi
systemctl restart velton-web
systemctl restart velton-bot
check
echo 'Сервисы запущены, /healthz отвечает.'
