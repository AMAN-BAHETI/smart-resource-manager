"""
=============================================================
  AI Smart Resource Manager — Web Server (Updated)
  File: app.py

  NEW in this version:
  - ML predictions run ON THE SERVER when data arrives
  - /setup-guide page: any new user gets their personal run command
  - /download route: serves agent.py to any registered user
  - Recommendations generated server-side for every user
=============================================================
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import (Flask, request, jsonify, render_template,
                   redirect, url_for, session, send_file)
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
from functools import wraps
import json, io, pickle, os
import numpy as np
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///smartmonitor.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

db = SQLAlchemy(app)

# ═══════════════════════════════════════════════════════════════
#  LOAD ML MODELS AT STARTUP (shared across all users)
# ═══════════════════════════════════════════════════════════════

MODELS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
_cpu_model_payload = None
_ram_model_payload = None

def load_ml_models():
    """
    Loads cpu_model.pkl and ram_model.pkl once at server startup.
    These models are shared — every user's data is fed through
    the same trained model to get their personal prediction.

    Think of it like a doctor (the model) who sees many patients
    (users) — same expertise applied to each person's unique data.
    """
    global _cpu_model_payload, _ram_model_payload
    try:
        cpu_path = os.path.join(MODELS_DIR, "cpu_model.pkl")
        ram_path = os.path.join(MODELS_DIR, "ram_model.pkl")
        if os.path.exists(cpu_path):
            with open(cpu_path, "rb") as f:
                _cpu_model_payload = pickle.load(f)
            print("  ✓ CPU model loaded")
        else:
            print("  ⚠ cpu_model.pkl not found — run ai_model.py first")
        if os.path.exists(ram_path):
            with open(ram_path, "rb") as f:
                _ram_model_payload = pickle.load(f)
            print("  ✓ RAM model loaded")
        else:
            print("  ⚠ ram_model.pkl not found — run ai_model.py first")
    except Exception as e:
        print(f"  ✗ Model load error: {e}")


def predict_for_user(user_id, current_cpu, current_ram):
    """
    Builds lag features from this user's recent history in the DB,
    then runs the shared ML model to predict their next CPU and RAM.

    FLOW:
      1. Fetch last 5 rows from DB for this specific user
      2. Build feature vector [current, lag1, lag2, lag3, roll3, roll5, hour, min]
      3. Feed into the loaded Random Forest model
      4. Return predicted next-5-second value

    This is called automatically every time agent.py pushes data.
    The prediction is stored in the DB and shown on the dashboard.
    """
    if not _cpu_model_payload or not _ram_model_payload:
        return None, None

    # Fetch recent history for this user from the database
    rows = (Metric.query
            .filter_by(user_id=user_id)
            .order_by(Metric.timestamp.desc())
            .limit(10)
            .all())
    rows = list(reversed(rows))  # oldest first

    if len(rows) < 3:
        return None, None  # not enough history yet

    def build_features(history_vals, current_val):
        """Build the same feature vector used during training."""
        vals = history_vals + [current_val]
        if len(vals) < 4:
            return None
        now    = datetime.utcnow()
        lag1   = vals[-2]
        lag2   = vals[-3]
        lag3   = vals[-4]
        roll3  = np.mean(vals[-3:])
        roll5  = np.mean(vals[-5:]) if len(vals) >= 5 else np.mean(vals)
        return np.array([[current_val, lag1, lag2, lag3,
                          roll3, roll5, now.hour, now.minute]])

    cpu_hist = [r.cpu_pct for r in rows if r.cpu_pct is not None]
    ram_hist = [r.ram_pct for r in rows if r.ram_pct is not None]

    cpu_pred = ram_pred = None
    try:
        cf = build_features(cpu_hist, current_cpu)
        if cf is not None:
            cpu_pred = float(np.clip(
                _cpu_model_payload["model"].predict(cf)[0], 0, 100))
    except Exception:
        pass
    try:
        rf = build_features(ram_hist, current_ram)
        if rf is not None:
            ram_pred = float(np.clip(
                _ram_model_payload["model"].predict(rf)[0], 0, 100))
    except Exception:
        pass

    return round(cpu_pred, 2) if cpu_pred else None, \
           round(ram_pred, 2) if ram_pred else None


# ═══════════════════════════════════════════════════════════════
#  SERVER-SIDE RECOMMENDATION ENGINE
# ═══════════════════════════════════════════════════════════════

def generate_recommendations(cpu, ram, disk, battery, plugged,
                              cpu_pred, ram_pred, processes):
    """
    Generates smart recommendations on the SERVER using:
    - Rule-based thresholds (instant, always works)
    - ML predictions (forward-looking alerts)
    - Process analysis (names the culprit)

    This means even if a user runs a very lightweight agent.py,
    the heavy analysis happens on your server.
    """
    recs = []

    # ── Rule-based ────────────────────────────────────────────
    if cpu >= 90:
        recs.append({"severity": "CRITICAL",
                     "title": f"CPU critically overloaded ({cpu:.1f}%)",
                     "detail": "Close all non-essential applications immediately.",
                     "source": "rule"})
    elif cpu >= 75:
        recs.append({"severity": "WARNING",
                     "title": f"CPU under heavy load ({cpu:.1f}%)",
                     "detail": "Reduce active applications and background tasks.",
                     "source": "rule"})

    if ram >= 90:
        recs.append({"severity": "CRITICAL",
                     "title": f"RAM critically full ({ram:.1f}%)",
                     "detail": "Close applications. System may start swapping to disk.",
                     "source": "rule"})
    elif ram >= 75:
        recs.append({"severity": "WARNING",
                     "title": f"RAM running low ({ram:.1f}%)",
                     "detail": "Close unused browser tabs and applications.",
                     "source": "rule"})

    if disk >= 90:
        recs.append({"severity": "CRITICAL",
                     "title": f"Disk almost full ({disk:.1f}%)",
                     "detail": "Delete large files and empty Recycle Bin.",
                     "source": "rule"})
    elif disk >= 80:
        recs.append({"severity": "WARNING",
                     "title": f"Disk filling up ({disk:.1f}%)",
                     "detail": "Clear Downloads folder and remove duplicate files.",
                     "source": "rule"})

    if battery is not None and not plugged:
        if battery <= 10:
            recs.append({"severity": "CRITICAL",
                         "title": f"Battery critically low ({battery:.1f}%)",
                         "detail": "Connect charger immediately.",
                         "source": "rule"})
        elif battery <= 20:
            recs.append({"severity": "WARNING",
                         "title": f"Battery low ({battery:.1f}%)",
                         "detail": "Connect charger within 15-20 minutes.",
                         "source": "rule"})

    # ── ML-based predictions ──────────────────────────────────
    if cpu_pred is not None:
        delta = cpu_pred - cpu
        if cpu_pred >= 80 and cpu < 80:
            recs.append({"severity": "WARNING",
                         "title": f"CPU spike predicted: {cpu:.1f}% → {cpu_pred:.1f}%",
                         "detail": "AI model predicts CPU will spike. Pause background tasks now.",
                         "source": "ml"})
        elif delta > 15:
            recs.append({"severity": "INFO",
                         "title": f"CPU rising fast (predicted {cpu_pred:.1f}%)",
                         "detail": "CPU usage trending upward quickly. Monitor for runaway processes.",
                         "source": "ml"})

    if ram_pred is not None:
        delta = ram_pred - ram
        if ram_pred >= 82 and ram < 82:
            recs.append({"severity": "WARNING",
                         "title": f"RAM pressure predicted: {ram:.1f}% → {ram_pred:.1f}%",
                         "detail": "AI model forecasts memory increase. Close unused apps now.",
                         "source": "ml"})

    # ── Process analysis ──────────────────────────────────────
    if processes:
        for p in processes[:5]:
            if p.get("cpu", 0) >= 25:
                recs.append({"severity": "WARNING",
                             "title": f"'{p['name']}' using {p['cpu']:.1f}% CPU",
                             "detail": f"This process (PID {p['pid']}) is consuming significant CPU. "
                                       f"Consider closing it if not essential.",
                             "source": "process"})
                break  # Only flag the worst one

    # ── Always show a tip ─────────────────────────────────────
    if not recs:
        recs.append({"severity": "TIP",
                     "title": "System running smoothly",
                     "detail": "No significant issues detected. Keep monitoring.",
                     "source": "rule"})
    elif len(recs) < 3:
        recs.append({"severity": "TIP",
                     "title": "Disable startup programs to improve boot time",
                     "detail": "Type 'msconfig' in Run dialog → Startup tab to manage auto-launch apps.",
                     "source": "rule"})

    return recs


# ═══════════════════════════════════════════════════════════════
#  DATABASE MODELS
# ═══════════════════════════════════════════════════════════════

class User(db.Model):
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    role          = db.Column(db.String(10), default="user")
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)
    metrics       = db.relationship("Metric", backref="user", lazy=True)

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)


class Metric(db.Model):
    id                   = db.Column(db.Integer, primary_key=True)
    user_id              = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    timestamp            = db.Column(db.DateTime, default=datetime.utcnow)
    cpu_pct              = db.Column(db.Float)
    ram_pct              = db.Column(db.Float)
    disk_pct             = db.Column(db.Float)
    battery_pct          = db.Column(db.Float)
    battery_plugged      = db.Column(db.Boolean)
    cpu_freq_mhz         = db.Column(db.Float)
    ram_used_mb          = db.Column(db.Float)
    disk_free_gb         = db.Column(db.Float)
    disk_read_mbps       = db.Column(db.Float)
    disk_write_mbps      = db.Column(db.Float)
    health_score         = db.Column(db.Float)
    process_json         = db.Column(db.Text)
    recommendations_json = db.Column(db.Text)
    cpu_prediction       = db.Column(db.Float)
    ram_prediction       = db.Column(db.Float)


# ═══════════════════════════════════════════════════════════════
#  AUTH
# ═══════════════════════════════════════════════════════════════

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login_page"))
        if session.get("role") != "admin":
            return jsonify({"error": "Admin access required"}), 403
        return f(*args, **kwargs)
    return decorated


# ═══════════════════════════════════════════════════════════════
#  UTILITY
# ═══════════════════════════════════════════════════════════════

def compute_health_score(cpu, ram, disk, battery=None, plugged=None):
    cpu_score  = max(0, 100 - cpu)
    ram_score  = max(0, 100 - ram)
    disk_score = max(0, 100 - disk)
    bat_score  = battery if (battery is not None and not plugged) else 100
    return round(cpu_score*0.35 + ram_score*0.35 + disk_score*0.20 + bat_score*0.10, 1)

def get_user_latest(user_id):
    return (Metric.query.filter_by(user_id=user_id)
            .order_by(Metric.timestamp.desc()).first())

def is_online(user_id, minutes=1):
    cutoff = datetime.utcnow() - timedelta(minutes=minutes)
    latest = get_user_latest(user_id)
    return bool(latest and latest.timestamp > cutoff)


# ═══════════════════════════════════════════════════════════════
#  PAGE ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/")
def index():
    if "user_id" not in session:
        return redirect(url_for("login_page"))
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))
    return redirect(url_for("user_dashboard"))

@app.route("/login", methods=["GET"])
def login_page():
    return render_template("login.html")

@app.route("/login", methods=["POST"])
def login_post():
    data     = request.get_json() or request.form
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    user = User.query.filter_by(username=username).first()
    if not user or not user.check_password(password):
        if request.is_json:
            return jsonify({"error": "Invalid credentials"}), 401
        return render_template("login.html", error="Invalid username or password")
    session.permanent  = True
    session["user_id"] = user.id
    session["username"]= user.username
    session["role"]    = user.role
    if request.is_json:
        return jsonify({"role": user.role, "username": user.username})
    return redirect(url_for("admin_dashboard" if user.role == "admin" else "user_dashboard"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_page"))

@app.route("/dashboard/user")
@login_required
def user_dashboard():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))
    return render_template("user_dashboard.html", username=session["username"])

@app.route("/dashboard/admin")
@admin_required
def admin_dashboard():
    return render_template("admin_dashboard.html", username=session["username"])


# ── NEW: Setup guide page ─────────────────────────────────────
@app.route("/setup-guide")
@login_required
def setup_guide():
    """
    After login, users land here to get their personal run command.
    Shows: download link + exact command with their username pre-filled.
    """
    return render_template("setup_guide.html",
                           username=session["username"],
                           server_url=request.host_url.rstrip("/"))

# ── NEW: Download agent.py ────────────────────────────────────
@app.route("/download/agent")
@login_required
def download_agent():
    """Serves agent.py as a file download to any logged-in user."""
    agent_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent.py")
    if not os.path.exists(agent_path):
        return "agent.py not found on server", 404
    return send_file(agent_path, as_attachment=True, download_name="agent.py")


# ═══════════════════════════════════════════════════════════════
#  API — AGENT  (called by agent.py on user's PC every 5s)
# ═══════════════════════════════════════════════════════════════

@app.route("/api/push", methods=["POST"])
def api_push():
    """
    This is the core endpoint. Every 5 seconds agent.py calls this.

    What happens here:
      1. Authenticate the user (username + password)
      2. Compute health score from raw metrics
      3. Run ML model → get CPU and RAM predictions for THIS user
      4. Generate smart recommendations (rule + ML + process)
      5. Save everything to SQLite
      6. Return prediction back to agent (so agent can show it locally too)
    """
    data = request.get_json()
    if not data:
        return jsonify({"error": "No data"}), 400

    user = User.query.filter_by(username=data.get("username")).first()
    if not user or not user.check_password(data.get("password", "")):
        return jsonify({"error": "Unauthorized"}), 401

    cpu_pct  = data.get("cpu_pct", 0)
    ram_pct  = data.get("ram_pct", 0)
    disk_pct = data.get("disk_pct", 0)
    battery  = data.get("battery_pct")
    plugged  = data.get("battery_plugged")
    processes= data.get("processes", [])

    # Step 1: Health score
    health = compute_health_score(cpu_pct, ram_pct, disk_pct, battery, plugged)

    # Step 2: ML Prediction — server runs YOUR trained model on their data
    cpu_pred, ram_pred = predict_for_user(user.id, cpu_pct, ram_pct)

    # Step 3: Generate recommendations server-side
    recs = generate_recommendations(
        cpu_pct, ram_pct, disk_pct, battery, plugged,
        cpu_pred, ram_pred, processes
    )

    # Step 4: Save to database
    m = Metric(
        user_id              = user.id,
        cpu_pct              = cpu_pct,
        ram_pct              = ram_pct,
        disk_pct             = disk_pct,
        battery_pct          = battery,
        battery_plugged      = plugged,
        cpu_freq_mhz         = data.get("cpu_freq_mhz"),
        ram_used_mb          = data.get("ram_used_mb"),
        disk_free_gb         = data.get("disk_free_gb"),
        disk_read_mbps       = data.get("disk_read_mbps"),
        disk_write_mbps      = data.get("disk_write_mbps"),
        health_score         = health,
        process_json         = json.dumps(processes),
        recommendations_json = json.dumps(recs),
        cpu_prediction       = cpu_pred,
        ram_prediction       = ram_pred,
    )
    db.session.add(m)

    # Keep only last 2000 rows per user
    old = (Metric.query.filter_by(user_id=user.id)
           .order_by(Metric.timestamp.asc()).all())
    if len(old) > 2000:
        for row in old[:len(old)-2000]:
            db.session.delete(row)

    db.session.commit()

    # Step 5: Return result to agent
    return jsonify({
        "status"        : "ok",
        "health_score"  : health,
        "cpu_prediction": cpu_pred,
        "ram_prediction": ram_pred,
        "recommendations": recs,
    })


# ═══════════════════════════════════════════════════════════════
#  API — USER DASHBOARD
# ═══════════════════════════════════════════════════════════════

@app.route("/api/user/live")
@login_required
def api_user_live():
    uid = session["user_id"]
    m   = get_user_latest(uid)
    if not m:
        return jsonify({"status": "no_data"})
    return jsonify({
        "status"          : "ok",
        "timestamp"       : m.timestamp.strftime("%H:%M:%S"),
        "cpu_pct"         : m.cpu_pct,
        "ram_pct"         : m.ram_pct,
        "disk_pct"        : m.disk_pct,
        "battery_pct"     : m.battery_pct,
        "battery_plugged" : m.battery_plugged,
        "ram_used_mb"     : m.ram_used_mb,
        "disk_free_gb"    : m.disk_free_gb,
        "cpu_freq_mhz"    : m.cpu_freq_mhz,
        "disk_read_mbps"  : m.disk_read_mbps,
        "disk_write_mbps" : m.disk_write_mbps,
        "health_score"    : m.health_score,
        "cpu_prediction"  : m.cpu_prediction,
        "ram_prediction"  : m.ram_prediction,
        "processes"       : json.loads(m.process_json or "[]"),
        "recommendations" : json.loads(m.recommendations_json or "[]"),
        "ml_active"       : _cpu_model_payload is not None,
    })

@app.route("/api/user/history")
@login_required
def api_user_history():
    uid    = session["user_id"]
    mins   = int(request.args.get("minutes", 60))
    cutoff = datetime.utcnow() - timedelta(minutes=mins)
    rows   = (Metric.query
              .filter(Metric.user_id==uid, Metric.timestamp>=cutoff)
              .order_by(Metric.timestamp.asc()).all())
    return jsonify([{
        "timestamp": r.timestamp.strftime("%H:%M:%S"),
        "cpu_pct"  : r.cpu_pct,
        "ram_pct"  : r.ram_pct,
        "disk_pct" : r.disk_pct,
        "health"   : r.health_score,
        "cpu_pred" : r.cpu_prediction,
        "ram_pred" : r.ram_prediction,
    } for r in rows])

pending_kills = {}

@app.route("/api/user/kill", methods=["POST"])
@login_required
def api_kill_process():
    pid = request.get_json().get("pid")
    if not pid:
        return jsonify({"error": "No PID"}), 400
    pending_kills[session["user_id"]] = int(pid)
    return jsonify({"status": "kill_requested", "pid": pid})

@app.route("/api/agent/pending_kills", methods=["GET","POST"])
def api_pending_kills():
    data = request.get_json() or {}
    user = User.query.filter_by(username=data.get("username")).first()
    if not user or not user.check_password(data.get("password", "")):
        return jsonify({"error": "Unauthorized"}), 401
    pid = pending_kills.pop(user.id, None)
    return jsonify({"kill_pid": pid})

@app.route("/api/user/export")
@login_required
def api_export_excel():
    uid    = session["user_id"]
    mins   = int(request.args.get("minutes", 60))
    cutoff = datetime.utcnow() - timedelta(minutes=mins)
    rows   = (Metric.query
              .filter(Metric.user_id==uid, Metric.timestamp>=cutoff)
              .order_by(Metric.timestamp.asc()).all())

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resource History"

    hfill  = PatternFill("solid", fgColor="1a2235")
    hfont  = Font(bold=True, color="FFFFFF", name="Calibri")
    hdrs   = ["Timestamp","CPU %","RAM %","Disk %","Battery %",
              "Health Score","CPU Predicted %","RAM Predicted %",
              "RAM Used MB","Disk Free GB","CPU Freq MHz"]

    for col, h in enumerate(hdrs, 1):
        c = ws.cell(row=1, column=col, value=h)
        c.font = hfont; c.fill = hfill
        c.alignment = Alignment(horizontal="center")
        ws.column_dimensions[get_column_letter(col)].width = 17

    for i, r in enumerate(rows, 2):
        ws.cell(i,1,  r.timestamp.strftime("%Y-%m-%d %H:%M:%S"))
        ws.cell(i,2,  round(r.cpu_pct or 0, 2))
        ws.cell(i,3,  round(r.ram_pct or 0, 2))
        ws.cell(i,4,  round(r.disk_pct or 0, 2))
        ws.cell(i,5,  round(r.battery_pct or 0,2) if r.battery_pct else "N/A")
        ws.cell(i,6,  round(r.health_score or 0, 2))
        ws.cell(i,7,  round(r.cpu_prediction,2) if r.cpu_prediction else "N/A")
        ws.cell(i,8,  round(r.ram_prediction,2) if r.ram_prediction else "N/A")
        ws.cell(i,9,  round(r.ram_used_mb or 0, 1))
        ws.cell(i,10, round(r.disk_free_gb or 0, 2))
        ws.cell(i,11, round(r.cpu_freq_mhz or 0, 0))
        hs  = r.health_score or 0
        col = "C6EFCE" if hs>=70 else ("FFEB9C" if hs>=40 else "FFC7CE")
        ws.cell(i,6).fill = PatternFill("solid", fgColor=col)

    out = io.BytesIO()
    wb.save(out); out.seek(0)
    fname = f"report_{session['username']}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return send_file(out,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True, download_name=fname)


# ═══════════════════════════════════════════════════════════════
#  API — ADMIN
# ═══════════════════════════════════════════════════════════════

@app.route("/api/admin/users")
@admin_required
def api_admin_users():
    users = User.query.filter_by(role="user").all()
    result = []
    for u in users:
        m = get_user_latest(u.id)
        result.append({
            "id"          : u.id,
            "username"    : u.username,
            "online"      : is_online(u.id),
            "last_seen"   : m.timestamp.strftime("%H:%M:%S") if m else "Never",
            "health_score": m.health_score if m else None,
            "ml_predicted": m.cpu_prediction is not None if m else False,
            "status"      : ("critical" if m and m.health_score < 40 else
                             "warning"  if m and m.health_score < 70 else
                             "good"     if m else "unknown"),
        })
    return jsonify(result)

@app.route("/api/admin/user/<int:uid>/trend")
@admin_required
def api_admin_user_trend(uid):
    rows = (Metric.query.filter_by(user_id=uid)
            .order_by(Metric.timestamp.desc()).limit(60).all())
    rows.reverse()
    return jsonify([{"timestamp": r.timestamp.strftime("%H:%M:%S"),
                     "health_score": r.health_score} for r in rows])


# ═══════════════════════════════════════════════════════════════
#  REGISTER + SETUP
# ═══════════════════════════════════════════════════════════════

@app.route("/api/register", methods=["POST"])
def api_register():
    data     = request.get_json()
    username = str(data.get("username","")).strip()
    password = str(data.get("password",""))
    if len(username) < 3:
        return jsonify({"error": "Username too short (min 3 chars)"}), 400
    if len(password) < 6:
        return jsonify({"error": "Password too short (min 6 chars)"}), 400
    if User.query.filter_by(username=username).first():
        return jsonify({"error": "Username already taken"}), 400
    user = User(username=username, role="user")
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return jsonify({"status": "ok", "message": f"Account created for {username}"})

@app.route("/setup")
def setup():
    if User.query.count() > 0:
        return "Setup already done.", 200
    admin = User(username="admin", role="admin")
    admin.set_password("admin123")
    db.session.add(admin)
    db.session.commit()
    return ("Setup complete! Admin: admin / admin123 "
            "<a href='/login'>Login</a>"), 200

@app.route("/api/ml-status")
def api_ml_status():
    return jsonify({
        "cpu_model": _cpu_model_payload is not None,
        "ram_model": _ram_model_payload is not None,
    })


# ═══════════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    print("\n AI Smart Resource Manager — Server starting...")
    load_ml_models()
    port  = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_ENV") != "production"
    app.run(host="0.0.0.0", port=port, debug=debug)
