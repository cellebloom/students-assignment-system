"""Start/stop the local portable PostgreSQL instance used by this project.

The project uses a bundled PostgreSQL 16.2 (installed via the `pgserver`
Python package) with its data directory at `.pgdata/` in the project root.
No system PostgreSQL is installed, and the Windows service manager is not
needed: `postgres.exe` is started directly.

Usage (from the project root):
    .venv\\Scripts\\python.exe _scripts\\pg_local.py start
    .venv\\Scripts\\python.exe _scripts\\pg_local.py stop
    .venv\\Scripts\\python.exe _scripts\\pg_local.py status

Note: on Windows the PostgreSQL main process needs OS signal permissions
between its own worker processes; starting it under a restricted sandbox
fails with "could not signal for checkpoint: Operation not permitted".
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / ".venv" / "Lib" / "site-packages" / "pgserver" / "pginstall" / "bin"
PGDATA = ROOT / ".pgdata"
PORT = "5432"
HOST = "127.0.0.1"


def _exe(name: str) -> str:
    return str(BIN / f"{name}.exe")


def status() -> int:
    done = subprocess.run([_exe("pg_isready"), "-h", HOST, "-p", PORT], capture_output=True, text=True)
    print(done.stdout.strip() or done.stderr.strip())
    return done.returncode


def start() -> int:
    if not (PGDATA / "PG_VERSION").exists():
        print(f"data directory not initialised: {PGDATA}", file=sys.stderr)
        print("Run: initdb -D .pgdata -U postgres -A trust -E UTF8", file=sys.stderr)
        return 1
    if status() == 0:
        print("PostgreSQL already running.")
        return 0
    proc = subprocess.Popen(
        [_exe("postgres"), "-D", str(PGDATA), "-p", PORT, "-h", HOST],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        time.sleep(0.5)
        if status() == 0:
            print(f"PostgreSQL started (pid {proc.pid}) on {HOST}:{PORT}")
            return 0
    print("PostgreSQL did not become ready in time; see .pgdata/server.log", file=sys.stderr)
    return 1


def stop() -> int:
    done = subprocess.run(
        [_exe("pg_ctl"), "-D", str(PGDATA), "-m", "fast", "stop"],
        capture_output=True, text=True,
    )
    print((done.stdout + done.stderr).strip())
    if status() == 0:
        # pg_ctl could not stop it (e.g. restricted token); fall back to the pid.
        pid_file = PGDATA / "postmaster.pid"
        if pid_file.exists():
            pid = int(pid_file.read_text().splitlines()[0])
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=False)
            time.sleep(1)
    return 0 if status() != 0 else 1


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    sys.exit({"start": start, "stop": stop, "status": status}.get(action, status)())
