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

import uvicorn
from bot.config import settings

if __name__ == "__main__":
    host = settings.web_host
    port = settings.web_port
    print("=" * 60)
    print(" 🌐 VelTon VPN Website & Admin Panel")
    print(f" URL: http://{host}:{port}")
    print(f" Admin Panel: http://{host}:{port}/admin-panel")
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
