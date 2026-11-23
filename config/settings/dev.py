"""Development settings: SQLite database, verbose logging, DEBUG on."""
from .base import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = list(ALLOWED_HOSTS) or ["localhost", "127.0.0.1"]  # noqa: F405
# The Django test client uses this host name in development and smoke checks.
for _host in ("testserver", "localhost", "127.0.0.1"):
    if _host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host)
LOG_LEVEL = "DEBUG"
