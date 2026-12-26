"""VelTon VPN — Web Server Runner.

Run locally:
    python run_web.py
Or on server:
    uvicorn web.app:app --host 0.0.0.0 --port 8080
"""

import os
import sys
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def main():
    import uvicorn
    from bot.config import settings

    host = settings.web_host
    port = settings.web_port
    address = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    if ":" in address:
        address = f"[{address}]"
    print("=" * 60)
    print(" VelTon VPN Website & Admin Panel")
    print(f" URL: http://{address}:{port}")
    print(f" Admin Panel: http://{address}:{port}/admin-panel")
    print("=" * 60)

    uvicorn.run(
        "web.app:app",
        host=host,
        port=port,
        access_log=False,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1,::1",
        # Auto-reload is a dev-only feature; enable explicitly with WEB_RELOAD=1
        reload=os.getenv("WEB_RELOAD", "0") == "1",
    )


if __name__ == "__main__":
    try:
        main()
    except ModuleNotFoundError as exc:
        # Report only the import name, never a traceback with local settings.
        module = (exc.name or "").split(".")[0]
        if module.isidentifier():
            print(f"Missing Python module: {module}", file=sys.stderr)
        sys.exit('Install dependencies: "' + sys.executable + '" -m pip install -r requirements.txt')
