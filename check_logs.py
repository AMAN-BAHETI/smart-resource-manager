"""
=============================================================
  AI Smart Resource Manager — Log Checker
  File: check_logs.py
  Run: python check_logs.py
  Place this in: web_app/ folder

  This script shows you EVERYTHING saved in the database:
  - All registered users
  - All data collected from each user
  - Recent logs with timestamps
  - Summary statistics
=============================================================
"""

import sqlite3
import os
import json
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "instance", "smartmonitor.db")

def separator(title=""):
    print("\n" + "="*65)
    if title:
        print(f"  {title}")
        print("="*65)

def connect():
    if not os.path.exists(DB_PATH):
        # Try alternate location
        alt = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "smartmonitor.db")
        if os.path.exists(alt):
            return sqlite3.connect(alt)
        print(f"\n❌ Database not found at:\n   {DB_PATH}")
        print("\n   Make sure app.py has been run at least once")
        print("   and at least one user has registered.")
        exit(1)
    return sqlite3.connect(DB_PATH)

def show_all_users(conn):
    separator("ALL REGISTERED USERS")
    cur = conn.cursor()
    cur.execute("""
        SELECT id, username, role, created_at
        FROM user
        ORDER BY id
    """)
    rows = cur.fetchall()
    if not rows:
        print("  No users found yet.")
        return

    print(f"  {'ID':<6} {'Username':<20} {'Role':<10} {'Registered At'}")
    print(f"  {'-'*6} {'-'*20} {'-'*10} {'-'*22}")
    for r in rows:
        print(f"  {r[0]:<6} {r[1]:<20} {r[2]:<10} {r[3]}")
    print(f"\n  Total users: {len(rows)}")

def show_row_counts(conn):
    separator("HOW MANY DATA ROWS PER USER")
    cur = conn.cursor()
    cur.execute("""
        SELECT u.username, u.role, COUNT(m.id) as rows,
               MIN(m.timestamp) as first_seen,
               MAX(m.timestamp) as last_seen
        FROM user u
        LEFT JOIN metric m ON m.user_id = u.id
        GROUP BY u.id
        ORDER BY rows DESC
    """)
    rows = cur.fetchall()
    print(f"  {'Username':<20} {'Role':<8} {'Rows':>6}  {'First Seen':<22} {'Last Seen'}")
    print(f"  {'-'*20} {'-'*8} {'-'*6}  {'-'*22} {'-'*22}")
    for r in rows:
        print(f"  {r[0]:<20} {r[1]:<8} {r[2]:>6}  {str(r[3]):<22} {str(r[4])}")

def show_latest_logs(conn, limit=10):
    separator(f"LATEST {limit} LOG ENTRIES (all users)")
    cur = conn.cursor()
    cur.execute(f"""
        SELECT u.username, m.timestamp,
               m.cpu_pct, m.ram_pct, m.disk_pct,
               m.battery_pct, m.health_score,
               m.cpu_prediction, m.ram_prediction
        FROM metric m
        JOIN user u ON u.id = m.user_id
        ORDER BY m.timestamp DESC
        LIMIT {limit}
    """)
    rows = cur.fetchall()
    if not rows:
        print("  No data logged yet. Make sure agent.py is running.")
        return

    print(f"  {'User':<15} {'Time':<22} {'CPU%':>6} {'RAM%':>6} "
          f"{'Disk%':>6} {'Bat%':>5} {'Health':>7} {'CPU→':>6} {'RAM→':>6}")
    print(f"  {'-'*15} {'-'*22} {'-'*6} {'-'*6} "
          f"{'-'*6} {'-'*5} {'-'*7} {'-'*6} {'-'*6}")

    for r in rows:
        bat  = f"{r[5]:.1f}" if r[5] else "N/A"
        cpup = f"{r[7]:.1f}" if r[7] else "N/A"
        ramp = f"{r[8]:.1f}" if r[8] else "N/A"
        print(f"  {r[0]:<15} {str(r[1]):<22} "
              f"{r[2]:>5.1f}% {r[3]:>5.1f}% {r[4]:>5.1f}% "
              f"{bat:>5} {r[6]:>7.1f} {cpup:>6} {ramp:>6}")

def show_user_detail(conn, username):
    separator(f"DETAILED LOGS FOR USER: {username.upper()}")
    cur = conn.cursor()

    # Get user
    cur.execute("SELECT id FROM user WHERE username=?", (username,))
    user = cur.fetchone()
    if not user:
        print(f"  User '{username}' not found.")
        return
    uid = user[0]

    # Stats
    cur.execute("""
        SELECT COUNT(*), AVG(cpu_pct), AVG(ram_pct),
               MIN(cpu_pct), MAX(cpu_pct),
               MIN(ram_pct), MAX(ram_pct),
               AVG(health_score)
        FROM metric WHERE user_id=?
    """, (uid,))
    s = cur.fetchone()
    if not s[0]:
        print(f"  No data for '{username}' yet.")
        return

    print(f"  Total readings   : {s[0]}")
    print(f"  Avg CPU          : {s[1]:.2f}%")
    print(f"  CPU range        : {s[3]:.1f}% → {s[4]:.1f}%")
    print(f"  Avg RAM          : {s[2]:.2f}%")
    print(f"  RAM range        : {s[5]:.1f}% → {s[6]:.1f}%")
    print(f"  Avg Health Score : {s[7]:.1f}")

    # Last 5 recommendations
    cur.execute("""
        SELECT recommendations_json, timestamp
        FROM metric
        WHERE user_id=? AND recommendations_json IS NOT NULL
        ORDER BY timestamp DESC LIMIT 1
    """, (uid,))
    rec_row = cur.fetchone()
    if rec_row:
        print(f"\n  Last recommendations (at {rec_row[1]}):")
        recs = json.loads(rec_row[0])
        for rec in recs:
            icon = {"CRITICAL":"🔴","WARNING":"⚠ ","INFO":"ℹ ","TIP":"💡"}.get(rec['severity'],'  ')
            print(f"    {icon} [{rec['severity']}] {rec['title']}")

    # Last 5 rows
    cur.execute("""
        SELECT timestamp, cpu_pct, ram_pct, disk_pct,
               health_score, cpu_prediction, ram_prediction
        FROM metric WHERE user_id=?
        ORDER BY timestamp DESC LIMIT 5
    """, (uid,))
    rows = cur.fetchall()
    print(f"\n  Last 5 readings:")
    print(f"  {'Timestamp':<22} {'CPU%':>6} {'RAM%':>6} "
          f"{'Disk%':>6} {'Health':>7} {'CPU→':>6} {'RAM→':>6}")
    print(f"  {'-'*22} {'-'*6} {'-'*6} {'-'*6} {'-'*7} {'-'*6} {'-'*6}")
    for r in rows:
        cpup = f"{r[5]:.1f}" if r[5] else " N/A"
        ramp = f"{r[6]:.1f}" if r[6] else " N/A"
        print(f"  {str(r[0]):<22} {r[1]:>5.1f}% {r[2]:>5.1f}% "
              f"{r[3]:>5.1f}% {r[4]:>7.1f} {cpup:>6} {ramp:>6}")

def show_online_status(conn):
    separator("ONLINE STATUS (active in last 60 seconds)")
    cur = conn.cursor()
    cur.execute("""
        SELECT u.username, u.role,
               MAX(m.timestamp) as last_seen,
               m.health_score
        FROM user u
        LEFT JOIN metric m ON m.user_id = u.id
        WHERE u.role = 'user'
        GROUP BY u.id
        ORDER BY last_seen DESC
    """)
    rows = cur.fetchall()
    if not rows:
        print("  No users found.")
        return

    from datetime import datetime, timedelta
    now    = datetime.now()
    cutoff = now - timedelta(seconds=60)

    for r in rows:
        last = r[2]
        if last:
            try:
                last_dt = datetime.strptime(last[:19], "%Y-%m-%d %H:%M:%S")
                online  = "🟢 ONLINE " if last_dt > cutoff else "⚫ offline"
                ago     = int((now - last_dt).total_seconds())
                ago_str = f"{ago}s ago" if ago < 60 else f"{ago//60}m ago"
            except:
                online  = "⚫ offline"
                ago_str = "unknown"
        else:
            online  = "⚫ never connected"
            ago_str = "—"

        health = f"{r[3]:.1f}" if r[3] else "N/A"
        print(f"  {online}  {r[0]:<20} health={health:<8} last seen: {ago_str}")

def show_process_logs(conn, username):
    separator(f"PROCESS DATA LOGGED FOR: {username.upper()}")
    cur = conn.cursor()
    cur.execute("SELECT id FROM user WHERE username=?", (username,))
    user = cur.fetchone()
    if not user:
        print(f"  User '{username}' not found.")
        return

    cur.execute("""
        SELECT timestamp, process_json
        FROM metric
        WHERE user_id=? AND process_json IS NOT NULL
        ORDER BY timestamp DESC LIMIT 1
    """, (user[0],))
    row = cur.fetchone()
    if not row:
        print("  No process data found yet.")
        return

    print(f"  Snapshot at: {row[0]}")
    procs = json.loads(row[1])
    print(f"\n  {'PID':<8} {'Name':<28} {'CPU%':>6} {'RAM%':>6} {'Status'}")
    print(f"  {'-'*8} {'-'*28} {'-'*6} {'-'*6} {'-'*10}")
    for p in procs[:12]:
        print(f"  {p['pid']:<8} {p['name']:<28} "
              f"{p['cpu']:>5.1f}% {p['mem']:>5.1f}% {p['status']}")


# ─────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────

def main():
    print("\n" + "="*65)
    print("  AI SMART RESOURCE MANAGER — DATABASE LOG VIEWER")
    print("="*65)
    print(f"  Database: {DB_PATH}")
    print(f"  Checked at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    conn = connect()

    show_all_users(conn)
    show_online_status(conn)
    show_row_counts(conn)
    show_latest_logs(conn, limit=15)

    # Show detail for each non-admin user
    cur = conn.cursor()
    cur.execute("SELECT username FROM user WHERE role='user'")
    users = [r[0] for r in cur.fetchall()]

    for username in users:
        show_user_detail(conn, username)
        show_process_logs(conn, username)

    separator("SUMMARY")
    cur.execute("SELECT COUNT(*) FROM metric")
    total_rows = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM user WHERE role='user'")
    total_users = cur.fetchone()[0]
    print(f"  Total users     : {total_users}")
    print(f"  Total log rows  : {total_rows}")
    print(f"  Database size   : {os.path.getsize(DB_PATH) / 1024:.1f} KB")
    print(f"\n  Run this script anytime to see updated logs.")
    print("="*65 + "\n")

    conn.close()


if __name__ == "__main__":
    main()
