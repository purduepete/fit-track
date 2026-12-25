"""Production entry point: serves the app on loopback. systemd stops it with SIGTERM, which uvicorn handles gracefully."""
import logging
import sys
from pathlib import Path

import uvicorn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

uvicorn.run("app.main:app", host="127.0.0.1", port=8791)
