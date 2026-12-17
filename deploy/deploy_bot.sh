#!/usr/bin/env bash
set -eu
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
if command -v python >/dev/null 2>&1; then
    exec python "$project_dir/deploy.py" "$@"
fi
exec python3 "$project_dir/deploy.py" "$@"
