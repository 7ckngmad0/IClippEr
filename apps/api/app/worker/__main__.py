import logging

from ..core.db import init_db
from .runner import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
init_db()
print("IClippEr worker running. Ctrl+C to stop.")
try:
    Worker().loop()
except KeyboardInterrupt:
    pass
