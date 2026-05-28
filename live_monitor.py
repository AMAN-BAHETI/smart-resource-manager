"""
=============================================================
  AI Smart Resource Manager — Live Terminal Monitor
  File: live_monitor.py
  Run: python live_monitor.py
  Place in: web_app/ folder

  Shows a live refreshing table of ALL users currently
  sending data — like a control room view.
  Updates every 3 seconds in the terminal.
  Press Ctrl+C to stop.
=============================================================
"""

import sqlite3
import os
import time
import json
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "instance", "smartmonitor.db")

def connect():
    alt = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "smartmonitor.db")
    path = DB_PATH if os.path.exists(DB_PATH) else alt
    return sqlite3.connect(path)

def clear():
    os.system('cls' if os.name == 'nt' else 'clear')

def bar(pct, width=16):
    if pct is None: return " " * width
    filled = int((pct / 100) * width)
    return "█" * filled + "░" * (width - filled)

def color_health(score):
    if score is None: return "  N/A  "
    if score >= 70:   return f" {score:.1f} ✓"
    if score >= 40:   return f" {score:.1f} !"
    return             f" {score:.1f} ✗"

def main():
    print("Starting Live Monitor... Press Ctrl+C to stop")
    time.sleep(1)

    while True:
        try:
            conn   = connect()
            cur    = conn.cursor()
            now    = datetime.now()
            cutoff = now - timedelta(seconds=90)

            # Get all users with their latest metric
            cur.execute("""
                SELECT u.id, u.username,
                       m.timestamp, m.cpu_pct, m.ram_pct,
                       m.disk_pct, m.battery_pct, m.battery_plugged,
                       m.health_score, m.cpu_prediction, m.ram_prediction,
                       m.recommendations_json, m.process_json
                FROM user u
                LEFT JOIN metric m ON m.id = (
                    SELECT id FROM metric
                    WHERE user_id = u.id
                    ORDER BY timestamp DESC LIMIT 1
                )
                WHERE u.role = 'user'
                ORDER BY m.timestamp DESC
            """)
            rows = cur.fetchall()

            # Total rows collected today
            cur.execute("""
                SELECT COUNT(*) FROM metric
                WHERE timestamp >= date('now')
            """)
            today_rows = cur.fetchone()[0]

            # Total rows ever
            cur.execute("SELECT COUNT(*) FROM metric")
            total_rows = cur.fetchone()[0]

            conn.close()

            clear()

            # ── Header ─────────────────────────────────────────
            print("╔" + "═"*63 + "╗")
            print("║  🖥  AI SMART RESOURCE MANAGER — LIVE CONTROL ROOM" + " "*12 + "║")
            print("╠" + "═"*63 + "╣")
            print(f"║  Time: {now.strftime('%Y-%m-%d  %H:%M:%S')}"
                  f"   Users: {len(rows)}"
                  f"   Logs today: {today_rows}"
                  f"   Total: {total_rows}" + " "*4 + "║")
            print("╠" + "═"*63 + "╣")

            if not rows:
                print("║  No users registered yet.  " + " "*36 + "║")
                print("╚" + "═"*63 + "╝")
            else:
                # ── Column headers ──────────────────────────────
                print(f"║  {'STATUS':<8} {'USER':<14} {'CPU':>5} {'RAM':>5} "
                      f"{'DISK':>5} {'BAT':>4} {'HEALTH':>7} {'CPU→':>5} ║")
                print("╠" + "─"*63 + "╣")

                for r in rows:
                    uid, uname, ts, cpu, ram, disk, bat, plug, \
                    health, cpup, ramp, recs_json, procs_json = r

                    # Online check
                    online = False
                    ago_str = "never"
                    if ts:
                        try:
                            ts_dt  = datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S")
                            online = ts_dt > cutoff
                            ago    = int((now - ts_dt).total_seconds())
                            ago_str = f"{ago}s ago" if ago < 60 else f"{ago//60}m ago"
                        except:
                            pass

                    status = "🟢 ON  " if online else "⚫ OFF "
                    cpu_s  = f"{cpu:.1f}%" if cpu  else "  N/A"
                    ram_s  = f"{ram:.1f}%" if ram  else "  N/A"
                    disk_s = f"{disk:.1f}%" if disk else "  N/A"
                    bat_s  = f"{bat:.0f}%{'⚡' if plug else '🔋'}" if bat else " N/A"
                    h_s    = color_health(health)
                    cpup_s = f"{cpup:.1f}%" if cpup else "  N/A"

                    print(f"║  {status:<8} {uname:<14} {cpu_s:>5} {ram_s:>5} "
                          f"{disk_s:>5} {bat_s:>4} {h_s:>7} {cpup_s:>5} ║")

                    # Show CPU bar
                    cpu_bar = bar(cpu)
                    ram_bar = bar(ram)
                    print(f"║  {'':8} CPU [{cpu_bar}]  RAM [{ram_bar}]  last: {ago_str:<8} ║")

                    # Show latest recommendation
                    if recs_json:
                        try:
                            recs = json.loads(recs_json)
                            if recs:
                                r0   = recs[0]
                                icon = {"CRITICAL":"🔴","WARNING":"⚠ ",
                                        "INFO":"ℹ ","TIP":"💡"}.get(r0['severity'],'  ')
                                title = r0['title'][:42]
                                print(f"║  {'':8} {icon} {title:<50} ║")
                        except:
                            pass

                    # Show top process
                    if procs_json:
                        try:
                            procs = json.loads(procs_json)
                            if procs:
                                p = procs[0]
                                print(f"║  {'':8} ⚙ Top: {p['name']:<20} "
                                      f"CPU {p['cpu']:.1f}%  RAM {p['mem']:.1f}%"
                                      + " "*10 + "║")
                        except:
                            pass

                    print("║" + "─"*63 + "║")

                print("╚" + "═"*63 + "╝")

            print(f"\n  Refreshing every 3 seconds | Ctrl+C to stop")
            print(f"  To see full logs run: python check_logs.py")

            time.sleep(3)

        except KeyboardInterrupt:
            print("\n\n✅ Live monitor stopped.")
            break
        except Exception as e:
            print(f"\nError: {e}")
            time.sleep(3)


if __name__ == "__main__":
    main()
