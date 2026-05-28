"""
=============================================================
  AI Smart Resource Manager — User Agent
  File: agent.py
  Run this on EACH USER'S PC (not the server)

  pip install psutil requests

  Usage:
    python agent.py --server https://your-app.onrender.com
                    --username user1
                    --password user123
=============================================================

What this does:
  - Reads CPU, RAM, Disk, Battery, Processes every 5 seconds
  - Sends data to the Flask server via HTTP POST
  - Polls server for kill requests and executes them locally
  - Runs as a lightweight background process
  - NO GUI needed on the user's machine
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import psutil
import requests
import time
import json
import argparse
from datetime import datetime

# ── CONFIG ─────────────────────────────────────────────────────
DEFAULT_SERVER   = "http://localhost:5000"
PUSH_INTERVAL    = 5      # seconds between pushes
KILL_POLL_EVERY  = 3      # poll for kill requests every N pushes
TOP_N_PROCESSES  = 15

# ── SIMPLE RECOMMENDATIONS ENGINE (local, no ML needed) ───────
def get_recommendations(cpu, ram, disk, battery):
    recs = []
    if cpu >= 90:
        recs.append({"severity": "CRITICAL", "title": f"CPU critically high ({cpu:.1f}%)",
                     "detail": "Close all non-essential applications immediately."})
    elif cpu >= 75:
        recs.append({"severity": "WARNING", "title": f"CPU under heavy load ({cpu:.1f}%)",
                     "detail": "Reduce active applications and background tasks."})

    if ram >= 90:
        recs.append({"severity": "CRITICAL", "title": f"RAM critically full ({ram:.1f}%)",
                     "detail": "Close applications. System may start swapping to disk."})
    elif ram >= 75:
        recs.append({"severity": "WARNING", "title": f"RAM running low ({ram:.1f}%)",
                     "detail": "Close unused browser tabs and applications."})

    if disk >= 90:
        recs.append({"severity": "CRITICAL", "title": f"Disk almost full ({disk:.1f}%)",
                     "detail": "Delete large files and empty Recycle Bin."})

    if battery is not None and battery <= 15:
        recs.append({"severity": "CRITICAL", "title": f"Battery critically low ({battery:.1f}%)",
                     "detail": "Connect charger immediately."})

    if not recs:
        recs.append({"severity": "TIP", "title": "System running smoothly",
                     "detail": "No significant issues detected."})
    return recs


# ── DATA COLLECTION ────────────────────────────────────────────
def collect():
    """Collects all system metrics and returns a dict."""
    cpu  = psutil.cpu_percent(interval=1)
    ram  = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    # Disk I/O speed
    io1 = psutil.disk_io_counters()
    time.sleep(0.5)
    io2 = psutil.disk_io_counters()
    MB  = 1024 * 1024
    GB  = 1024 * 1024 * 1024

    read_mbps  = round((io2.read_bytes  - io1.read_bytes)  / MB / 0.5, 3) if io1 else 0
    write_mbps = round((io2.write_bytes - io1.write_bytes) / MB / 0.5, 3) if io1 else 0

    bat = psutil.sensors_battery()

    # Processes
    processes = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent", "status"]):
        try:
            processes.append({
                "pid"   : p.info["pid"],
                "name"  : p.info["name"][:30],
                "cpu"   : round(p.info["cpu_percent"] or 0, 1),
                "mem"   : round(p.info["memory_percent"] or 0, 1),
                "status": p.info["status"],
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    processes.sort(key=lambda x: x["cpu"], reverse=True)
    processes = processes[:TOP_N_PROCESSES]

    cpu_freq = psutil.cpu_freq()

    return {
        "cpu_pct"         : round(cpu, 2),
        "ram_pct"         : round(ram.percent, 2),
        "disk_pct"        : round(disk.percent, 2),
        "battery_pct"     : round(bat.percent, 2) if bat else None,
        "battery_plugged" : bat.power_plugged       if bat else None,
        "cpu_freq_mhz"    : round(cpu_freq.current, 1) if cpu_freq else None,
        "ram_used_mb"     : round(ram.used / MB, 1),
        "disk_free_gb"    : round(disk.free / GB, 2),
        "disk_read_mbps"  : read_mbps,
        "disk_write_mbps" : write_mbps,
        "processes"       : processes,
        "recommendations" : get_recommendations(
                                cpu, ram.percent, disk.percent,
                                bat.percent if bat else None),
    }


# ── PUSH TO SERVER ─────────────────────────────────────────────
def push(server, username, password, data):
    payload = {"username": username, "password": password, **data}
    r = requests.post(f"{server}/api/push", json=payload, timeout=10)
    return r.json()


# ── POLL FOR KILL REQUESTS ─────────────────────────────────────
def check_kill(server, username, password):
    """
    Asks the server if the user requested a process kill via the dashboard.
    If yes, kills the process locally using psutil.
    """
    try:
        r = requests.get(f"{server}/api/agent/pending_kills",
                          json={"username": username, "password": password},
                          timeout=5)
        data = r.json()
        pid = data.get("kill_pid")
        if pid:
            try:
                p = psutil.Process(int(pid))
                name = p.name()
                p.terminate()
                print(f"  [kill] Terminated '{name}' (PID {pid})")
            except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
                print(f"  [kill] Could not kill PID {pid}: {e}")
    except Exception as e:
        print(f"  [warn] Kill poll failed: {e}")


# ── MAIN LOOP ──────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="AI Smart Resource Manager — User Agent")
    parser.add_argument("--server",   default=DEFAULT_SERVER,
                        help="Server URL (default: http://localhost:5000)")
    parser.add_argument("--username", required=True, help="Your username")
    parser.add_argument("--password", required=True, help="Your password")
    parser.add_argument("--interval", type=int, default=PUSH_INTERVAL,
                        help="Push interval in seconds (default: 5)")
    args = parser.parse_args()

    print("=" * 55)
    print("  AI Smart Resource Manager — Agent")
    print("=" * 55)
    print(f"  Server   : {args.server}")
    print(f"  Username : {args.username}")
    print(f"  Interval : {args.interval}s")
    print(f"  Press Ctrl+C to stop\n")

    # Prime CPU measurement
    psutil.cpu_percent(interval=1)

    push_count = 0

    try:
        while True:
            ts = datetime.now().strftime("%H:%M:%S")
            try:
                data   = collect()
                result = push(args.server, args.username, args.password, data)
                health = result.get("health_score", "?")
                print(f"  [{ts}] CPU {data['cpu_pct']:.1f}%  "
                      f"RAM {data['ram_pct']:.1f}%  "
                      f"Health {health}  ✓")
            except requests.ConnectionError:
                print(f"  [{ts}] Cannot reach server {args.server} — retrying…")
            except Exception as e:
                print(f"  [{ts}] Error: {e}")

            push_count += 1
            if push_count % KILL_POLL_EVERY == 0:
                check_kill(args.server, args.username, args.password)

            time.sleep(args.interval)

    except KeyboardInterrupt:
        print("\n✅ Agent stopped.")


if __name__ == "__main__":
    main()
