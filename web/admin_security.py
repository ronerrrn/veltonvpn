"""Single web administrator. Run python -m web.admin_security from the service cwd."""
import argparse
import base64
from contextlib import contextmanager
import getpass
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time

from bot.config import settings

WINDOW = 900
IP_LIMIT = 5
ACCOUNT_LIMIT = 20
SESSION_TTL = 12 * 3600


def _key():
    value = settings.web_secret_key.strip()
    if len(value.encode()) < 32 or value == "change_this_to_a_random_secure_secret_key":
        raise ValueError("Configure a random WEB_SECRET_KEY")
    return value.encode()


def _mac(label, data):
    return hmac.digest(_key(), label + b"\0" + data, "sha256")


def _seed(salt):
    # Per-enrollment PRF key. SQLite never stores the actual authenticator seed.
    return _mac(b"totp-v1", salt)[:20]


def totp(seed, counter):
    """RFC 6238, SHA-1, 30 seconds, six digits."""
    digest = hmac.digest(seed, counter.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1000000:06d}"


def _match(salt, code, now, last):
    if not re.fullmatch("[0-9]{6}", code):
        return None
    seed = _seed(salt)
    step = now // 30
    matches = [i for i in range(step - 1, step + 2)
               if hmac.compare_digest(totp(seed, i), code)]
    return max(matches) if matches and min(matches) > last else None


def _session_hash(token):
    account = settings.web_admin_username.strip() + "\0" + settings.web_admin_password
    return _mac(b"session-v1", token.encode() + b"\0" + account.encode())


@contextmanager
def _state(*, create=False, write=False):
    directory = Path(settings.web_admin_state_dir).resolve()
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and directory.stat().st_mode & 0o077:
        raise PermissionError("Admin directory must be private")
    path = directory / "state.sqlite3"
    mode = "rwc" if create else "rw" if write else "ro"
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=3)
    try:
        if create:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS factor (
                    id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, last_step INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS recovery (digest BLOB PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS sessions (digest BLOB PRIMARY KEY, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS failures (addr BLOB NOT NULL, at INTEGER NOT NULL);
            """)
        with db:
            if write or create:
                db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


def enroll(salt, code, *, reset=False):
    """Commit only after the new authenticator proves possession."""
    step = _match(salt, code, int(time.time()), -1)
    if step is None:
        raise ValueError("Invalid code")
    codes = [secrets.token_hex(16) for _ in range(10)]
    with _state(create=True) as db:
        if not reset and db.execute("SELECT 1 FROM factor").fetchone():
            raise ValueError("Already enrolled")
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM failures")
        db.execute("DELETE FROM recovery")
        db.execute("INSERT OR REPLACE INTO factor VALUES (1, ?, ?)", (salt, step))
        db.executemany("INSERT INTO recovery VALUES (?)",
                       [(_mac(b"recovery", c.encode()),) for c in codes])
    return codes


def authenticate(address, username, password, code):
    """Return HTTP status and an opaque token only after both factors succeed."""
    user = settings.web_admin_username.strip()
    expected = settings.web_admin_password
    if not user or not expected.strip() or expected == "your_secure_password":
        return 503, None
    addr = _mac(b"ip", address.encode())
    with _state(write=True) as db:
        now = int(time.time())
        db.execute("DELETE FROM failures WHERE at <= ?", (now - WINDOW,))
        count, local = db.execute(
            "SELECT count(*), count(*) FILTER (WHERE addr=?) FROM failures", (addr,)
        ).fetchone()
        if local >= IP_LIMIT or count >= ACCOUNT_LIMIT:
            return 429, None
        row = db.execute("SELECT salt,last_step FROM factor").fetchone()
        if not row:
            return 503, None
        valid_user = hmac.compare_digest(username.strip().encode(), user.encode())
        valid_pass = hmac.compare_digest(password.encode(), expected.encode())
        verified = False
        if valid_user and valid_pass:
            salt, last = row
            code = code.strip()
            step = _match(salt, code, now, last)
            if step is not None:
                db.execute("UPDATE factor SET last_step=?", (step,))
                verified = True
            elif re.fullmatch("[0-9a-f]{32}", code):
                digest = _mac(b"recovery", code.encode())
                verified = db.execute("DELETE FROM recovery WHERE digest=?", (digest,)).rowcount == 1
                if verified:
                    db.execute("DELETE FROM sessions")
        if not verified:
            db.execute("INSERT INTO failures VALUES (?,?)", (addr, now))
            return 401, None
        db.execute("DELETE FROM failures WHERE addr=?", (addr,))
        db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO sessions VALUES (?,?)", (_session_hash(token), now + SESSION_TTL))
        return 302, token


def valid_session(token):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return False
    with _state() as db:
        return bool(db.execute("SELECT 1 FROM sessions WHERE digest=? AND expires>?",
                               (_session_hash(token), int(time.time()))).fetchone())


def revoke(token=None):
    with _state(write=True) as db:
        if token is None:
            db.execute("DELETE FROM sessions")
        else:
            db.execute("DELETE FROM sessions WHERE digest=?", (_session_hash(token),))


def main():
    parser = argparse.ArgumentParser(description="Локальное управление 2FA веб-админки")
    parser.add_argument("command", choices=["setup", "reset", "revoke"])
    args = parser.parse_args()
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise SystemExit("Требуется личный интерактивный терминал")
    if args.command == "revoke":
        revoke()
        print("Все веб-сессии отозваны")
        return
    if not settings.web_admin_password.strip() or settings.web_admin_password == "your_secure_password":
        raise SystemExit("Настройте WEB_ADMIN_PASSWORD")
    if args.command == "reset" and input("Заменить фактор и отозвать все сессии? Введите RESET: ") != "RESET":
        raise SystemExit("Отмена")
    salt = secrets.token_bytes(32)
    print("Добавьте аккаунт VelTon вручную. TOTP, SHA1, 6 цифр, 30 секунд.")
    print(base64.b32encode(_seed(salt)).decode())
    codes = enroll(salt, getpass.getpass("Проверочный код: ").strip(), reset=args.command == "reset")
    print("Сохраните одноразовые резервные коды офлайн. Повторного показа нет.")
    print(*codes, sep="\n")


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError):
        raise SystemExit("Операция не выполнена. Проверьте конфигурацию, права, код и наличие привязки.") from None
