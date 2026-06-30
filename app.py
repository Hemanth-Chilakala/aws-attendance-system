"""
Smart Facial Attendance System — Flask Backend
Cloud face recognition via AWS Rekognition.

Updated features:
- Separate user portal (/) and admin portal (/admin)
- Admin login with hardcoded password
- Cloudflare Tunnel / reverse-proxy friendly IP handling
- User attendance history lookup and confirmation page
- Admin stats, present/absent lists, CSV export, person deletion
- Optional browser geofence support for the new user portal

aws_face_service.py remains unchanged.
"""

import csv
import io
import math
import os
import re
import sqlite3
import traceback
from datetime import date, datetime
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from aws_face_service import AWSFaceService

load_dotenv()

# ---------------------------------------------------------------------------
# Admin password. Set ADMIN_PASSWORD in your .env; the default below is only a
# placeholder for local testing and must be changed before deploying publicly.
# ---------------------------------------------------------------------------
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "change-this-admin-password")
DEFAULT_FLASK_SECRET = "change-this-flask-secret-before-production"

# Optional geofence settings for the browser user portal.
ATTENDANCE_SITE_NAME = os.getenv("ATTENDANCE_SITE_NAME", "Attendance Site")


def _read_float_env(name: str):
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        print(f"⚠️  Invalid float value for {name}: {value}")
        return None


GEOFENCE_LATITUDE = _read_float_env("ATTENDANCE_LATITUDE")
GEOFENCE_LONGITUDE = _read_float_env("ATTENDANCE_LONGITUDE")
try:
    GEOFENCE_RADIUS_METERS = int(os.getenv("ATTENDANCE_RADIUS_METERS", "150"))
except ValueError:
    GEOFENCE_RADIUS_METERS = 150

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", DEFAULT_FLASK_SECRET)
app.config["PROPAGATE_EXCEPTIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

# ---------------------------------------------------------------------------
# Error helpers
# ---------------------------------------------------------------------------

def _is_api_request() -> bool:
    return request.path.startswith("/api/")


def _render_error(code: int, title: str, message: str):
    if _is_api_request():
        return jsonify({"error": title, "message": message}), code
    return (
        render_template(
            "error.html",
            code=code,
            title=title,
            message=message,
            site_name=ATTENDANCE_SITE_NAME,
        ),
        code,
    )


@app.errorhandler(404)
def not_found(e):
    return _render_error(404, "Route not found", str(e))


@app.errorhandler(405)
def method_not_allowed(e):
    return _render_error(405, "Method not allowed", str(e))


@app.errorhandler(500)
def internal_error(e):
    traceback.print_exc()
    return _render_error(500, "Internal server error", str(e))


@app.errorhandler(Exception)
def unhandled_exception(e):
    if isinstance(e, HTTPException):
        return _render_error(e.code or 500, e.name, e.description)
    traceback.print_exc()
    return _render_error(500, "Unexpected error", str(e))


# ---------------------------------------------------------------------------
# AWS setup
# ---------------------------------------------------------------------------
AWS_KEY = os.getenv("AWS_ACCESS_KEY_ID", "")
AWS_SECRET = os.getenv("AWS_SECRET_ACCESS_KEY", "")
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")

face_svc = None
aws_error = None

if AWS_KEY and AWS_SECRET:
    try:
        face_svc = AWSFaceService(AWS_KEY, AWS_SECRET, AWS_REGION)
        print("✅  AWS Rekognition connected")
    except Exception as e:
        aws_error = str(e)
        traceback.print_exc()
        print(f"⚠️  AWS connection failed: {e}")
else:
    aws_error = "AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY not set in .env"
    print(f"⚠️  {aws_error}")

# ---------------------------------------------------------------------------
# SQLite helpers
# ---------------------------------------------------------------------------
DB_PATH = os.path.join(os.path.dirname(__file__), "attendance.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn



def _ensure_column(conn: sqlite3.Connection, table_name: str, column_name: str, definition: str):
    existing_columns = {
        row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    if column_name not in existing_columns:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")



def init_db():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS persons (
                person_id  TEXT PRIMARY KEY,
                name       TEXT NOT NULL,
                role       TEXT DEFAULT '',
                face_id    TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS attendance (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                person_id         TEXT,
                name              TEXT,
                timestamp         TEXT,
                date              TEXT,
                status            TEXT DEFAULT 'present',
                confidence        REAL,
                source_ip         TEXT,
                user_agent        TEXT,
                marked_via        TEXT DEFAULT 'legacy_api',
                latitude          REAL,
                longitude         REAL,
                location_status   TEXT DEFAULT '',
                location_accuracy REAL
            )
            """
        )

        # Backwards-compatible migration for older databases.
        _ensure_column(conn, "attendance", "confidence", "REAL")
        _ensure_column(conn, "attendance", "source_ip", "TEXT")
        _ensure_column(conn, "attendance", "user_agent", "TEXT")
        _ensure_column(conn, "attendance", "marked_via", "TEXT DEFAULT 'legacy_api'")
        _ensure_column(conn, "attendance", "latitude", "REAL")
        _ensure_column(conn, "attendance", "longitude", "REAL")
        _ensure_column(conn, "attendance", "location_status", "TEXT DEFAULT ''")
        _ensure_column(conn, "attendance", "location_accuracy", "REAL")

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_attendance_person_date ON attendance(person_id, date)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attendance_date ON attendance(date)")


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def is_admin_authenticated() -> bool:
    return bool(session.get("admin_authenticated"))



def admin_api_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not is_admin_authenticated():
            return jsonify({"error": "Authentication required"}), 401
        return view_func(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------

def geofence_enabled() -> bool:
    return (
        GEOFENCE_LATITUDE is not None
        and GEOFENCE_LONGITUDE is not None
        and GEOFENCE_RADIUS_METERS > 0
    )



def get_public_config() -> dict:
    return {
        "site_name": ATTENDANCE_SITE_NAME,
        "today": date.today().isoformat(),
        "geofence": {
            "enabled": geofence_enabled(),
            "latitude": GEOFENCE_LATITUDE,
            "longitude": GEOFENCE_LONGITUDE,
            "radius_meters": GEOFENCE_RADIUS_METERS,
        },
    }



def get_real_ip() -> str:
    # Cloudflare Tunnel may set CF-Connecting-IP; fall back to forwarded headers.
    cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
    if cf_ip:
        return cf_ip

    forwarded_for = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()

    x_real_ip = request.headers.get("X-Real-IP", "").strip()
    if x_real_ip:
        return x_real_ip

    return request.remote_addr or ""



def parse_optional_float(raw_value):
    if raw_value is None:
        return None
    raw_value = str(raw_value).strip()
    if raw_value == "":
        return None
    try:
        return float(raw_value)
    except ValueError:
        return None



def normalize_person_id(raw_value: str) -> str:
    raw_value = (raw_value or "").strip()
    if not raw_value:
        return ""
    raw_value = raw_value.replace(" ", "-")
    raw_value = re.sub(r"[^A-Za-z0-9_-]", "", raw_value)
    return raw_value[:64]



def haversine_meters(lat1, lon1, lat2, lon2) -> float:
    radius = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return radius * c



def evaluate_location(latitude, longitude, accuracy=None) -> dict:
    if not geofence_enabled():
        return {
            "enabled": False,
            "status": "disabled",
            "within_range": True,
            "distance_meters": None,
            "radius_meters": GEOFENCE_RADIUS_METERS,
            "message": "Location check is disabled.",
        }

    if latitude is None or longitude is None:
        return {
            "enabled": True,
            "status": "missing",
            "within_range": False,
            "distance_meters": None,
            "radius_meters": GEOFENCE_RADIUS_METERS,
            "accuracy_meters": accuracy,
            "message": f"Location required. You must allow location access near {ATTENDANCE_SITE_NAME}.",
        }

    distance = haversine_meters(latitude, longitude, GEOFENCE_LATITUDE, GEOFENCE_LONGITUDE)
    within_range = distance <= GEOFENCE_RADIUS_METERS
    if within_range:
        message = f"Within allowed range of {ATTENDANCE_SITE_NAME}."
        status = "within_range"
    else:
        message = f"You are outside the allowed attendance range for {ATTENDANCE_SITE_NAME}."
        status = "out_of_range"

    return {
        "enabled": True,
        "status": status,
        "within_range": within_range,
        "distance_meters": round(distance, 1),
        "radius_meters": GEOFENCE_RADIUS_METERS,
        "accuracy_meters": accuracy,
        "message": message,
    }



def extract_image_bytes():
    content_type = request.content_type or ""
    if "multipart" in content_type:
        image_file = request.files.get("image")
        if not image_file:
            return None, "No image in request"
        image_bytes = image_file.read()
    else:
        image_bytes = request.data

    if not image_bytes:
        return None, "Empty image received"

    return image_bytes, None



def get_today_snapshot() -> dict:
    today = date.today().isoformat()
    with get_db() as conn:
        records = conn.execute(
            "SELECT * FROM attendance WHERE date=? ORDER BY timestamp DESC", (today,)
        ).fetchall()
        people = conn.execute(
            "SELECT person_id, name, role, created_at FROM persons ORDER BY name"
        ).fetchall()

    present_ids = {row["person_id"] for row in records}
    absent_people = [dict(person) for person in people if person["person_id"] not in present_ids]

    people_by_id = {person["person_id"]: dict(person) for person in people}
    present_list = []
    for row in records:
        record = dict(row)
        role = people_by_id.get(row["person_id"], {}).get("role", "")
        record["role"] = role
        present_list.append(record)

    return {
        "date": today,
        "total_registered": len(people),
        "present": len(records),
        "absent": max(len(people) - len(records), 0),
        "records": [dict(r) for r in records],
        "present_list": present_list,
        "absent_list": absent_people,
        "people": [dict(p) for p in people],
    }



def fetch_attendance_records(query: str = "", person_id: str = "", date_from: str = "", date_to: str = ""):
    sql = (
        "SELECT id, person_id, name, timestamp, date, status, confidence, marked_via, "
        "source_ip, location_status, latitude, longitude, location_accuracy "
        "FROM attendance WHERE 1=1"
    )
    params = []

    if person_id:
        sql += " AND person_id = ?"
        params.append(person_id)

    if query:
        like_value = f"%{query}%"
        sql += " AND (person_id LIKE ? OR name LIKE ?)"
        params.extend([like_value, like_value])

    if date_from:
        sql += " AND date >= ?"
        params.append(date_from)

    if date_to:
        sql += " AND date <= ?"
        params.append(date_to)

    sql += " ORDER BY date DESC, timestamp DESC, id DESC"

    with get_db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]



def handle_register_request():
    if not face_svc:
        return {"error": f"AWS not configured: {aws_error}"}, 500

    name = request.form.get("name", "").strip()
    role = request.form.get("role", "").strip()
    requested_person_id = normalize_person_id(request.form.get("person_id", ""))
    image_file = request.files.get("image")

    if not name:
        return {"error": "Name is required"}, 400
    if not image_file:
        return {"error": "Photo is required"}, 400

    image_bytes = image_file.read()
    if len(image_bytes) == 0:
        return {"error": "Uploaded file is empty"}, 400

    if requested_person_id:
        person_id = requested_person_id
    else:
        person_id = f"p_{int(datetime.now().timestamp() * 1000)}"

    with get_db() as conn:
        existing = conn.execute(
            "SELECT person_id FROM persons WHERE person_id = ?", (person_id,)
        ).fetchone()
        if existing:
            return {"error": f"Person ID '{person_id}' already exists. Use a different ID."}, 409

    result = face_svc.index_face(person_id, name, image_bytes)
    if not result.get("success"):
        return {"error": result.get("error", "Face indexing failed")}, 400

    with get_db() as conn:
        conn.execute(
            "INSERT INTO persons (person_id, name, role, face_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (person_id, name, role, result["face_id"], datetime.now().isoformat()),
        )

    return {
        "success": True,
        "person_id": person_id,
        "name": name,
        "role": role,
        "face_id": result["face_id"],
    }, 200



def identify_and_mark(*, enforce_geofence: bool, marked_via: str):
    if not face_svc:
        return {"status": "error", "message": f"AWS not configured: {aws_error}"}, 500

    image_bytes, error_message = extract_image_bytes()
    if error_message:
        return {"status": "error", "message": error_message}, 400

    latitude = parse_optional_float(request.form.get("latitude"))
    longitude = parse_optional_float(request.form.get("longitude"))
    accuracy = parse_optional_float(request.form.get("accuracy"))
    location_info = evaluate_location(latitude, longitude, accuracy)

    if enforce_geofence and location_info["enabled"] and location_info["status"] == "missing":
        return {
            "status": "location_required",
            "message": location_info["message"],
            "location": location_info,
        }, 400

    if enforce_geofence and location_info["enabled"] and not location_info["within_range"]:
        return {
            "status": "out_of_range",
            "message": location_info["message"],
            "location": location_info,
        }, 403

    result = face_svc.search_face(image_bytes)
    status = result.get("status")

    if status == "no_face":
        return {"status": "no_face", "message": "No face detected"}, 200

    if status == "unknown":
        return {"status": "unknown", "message": "Face not recognised"}, 200

    person_id = result["person_id"]
    name = result["name"]
    confidence = result["confidence"]
    today = date.today().isoformat()
    now_iso = datetime.now().isoformat()
    source_ip = get_real_ip()
    user_agent = request.headers.get("User-Agent", "")

    with get_db() as conn:
        existing = conn.execute(
            "SELECT id, timestamp FROM attendance WHERE person_id=? AND date=? ORDER BY id DESC LIMIT 1",
            (person_id, today),
        ).fetchone()

        if not existing:
            cursor = conn.execute(
                """
                INSERT INTO attendance (
                    person_id,
                    name,
                    timestamp,
                    date,
                    status,
                    confidence,
                    source_ip,
                    user_agent,
                    marked_via,
                    latitude,
                    longitude,
                    location_status,
                    location_accuracy
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    person_id,
                    name,
                    now_iso,
                    today,
                    "present",
                    confidence,
                    source_ip,
                    user_agent,
                    marked_via,
                    latitude,
                    longitude,
                    location_info.get("status", ""),
                    accuracy,
                ),
            )
            attendance_id = cursor.lastrowid
            attendance_timestamp = now_iso
            already_marked = False
        else:
            attendance_id = existing["id"]
            attendance_timestamp = existing["timestamp"]
            already_marked = True

    response_payload = {
        "status": "recognised",
        "name": name,
        "person_id": person_id,
        "confidence": confidence,
        "already_marked": already_marked,
        "attendance_id": attendance_id,
        "attendance_date": today,
        "attendance_timestamp": attendance_timestamp,
        "source_ip": source_ip,
        "location": location_info,
        "message": (
            f"{name} — Already marked" if already_marked else f"Welcome, {name}! ✓"
        ),
    }
    return response_payload, 200


init_db()


# ---------------------------------------------------------------------------
# HTML routes
# ---------------------------------------------------------------------------
@app.route("/")
def dashboard():
    return render_template(
        "index.html",
        site_name=ATTENDANCE_SITE_NAME,
        public_config=get_public_config(),
    )


@app.route("/attendance/confirmed/<person_id>")
def user_confirmation(person_id):
    today = date.today().isoformat()
    with get_db() as conn:
        person = conn.execute(
            "SELECT person_id, name, role, created_at FROM persons WHERE person_id=?",
            (person_id,),
        ).fetchone()
        record = conn.execute(
            "SELECT * FROM attendance WHERE person_id=? AND date=? ORDER BY id DESC LIMIT 1",
            (person_id, today),
        ).fetchone()

    if not person or not record:
        return _render_error(
            404,
            "Confirmation not found",
            "No attendance entry was found for this person today.",
        )

    return render_template(
        "user_confirmation.html",
        site_name=ATTENDANCE_SITE_NAME,
        person=dict(person),
        record=dict(record),
        already_marked=request.args.get("already", "0") == "1",
    )


@app.route("/admin")
def admin_portal():
    if is_admin_authenticated():
        return render_template(
            "admin_dashboard.html",
            site_name=ATTENDANCE_SITE_NAME,
            aws_connected=face_svc is not None,
        )
    return render_template(
        "admin_login.html",
        site_name=ATTENDANCE_SITE_NAME,
        aws_connected=face_svc is not None,
    )


@app.route("/admin/login", methods=["POST"])
def admin_login():
    password = request.form.get("password", "")
    if password == ADMIN_PASSWORD:
        session["admin_authenticated"] = True
        flash("Admin login successful.", "success")
        return redirect(url_for("admin_portal"))

    session.pop("admin_authenticated", None)
    flash("Invalid admin password.", "error")
    return redirect(url_for("admin_portal"))


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("admin_portal"))


# ---------------------------------------------------------------------------
# Legacy / existing API routes (kept working)
# ---------------------------------------------------------------------------
@app.route("/api/status")
def status():
    return jsonify(
        {
            "ok": face_svc is not None,
            "aws_connected": face_svc is not None,
            "aws_error": aws_error,
            "region": AWS_REGION,
            "site_name": ATTENDANCE_SITE_NAME,
            "geofence_enabled": geofence_enabled(),
            "real_ip": get_real_ip(),
        }
    )


@app.route("/api/people", methods=["GET"])
def get_people():
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT person_id, name, role, created_at FROM persons ORDER BY name"
            ).fetchall()
        return jsonify([dict(r) for r in rows])
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route("/api/register", methods=["POST"])
def register():
    try:
        payload, status_code = handle_register_request()
        return jsonify(payload), status_code
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route("/api/identify", methods=["POST"])
def identify():
    try:
        payload, status_code = identify_and_mark(
            enforce_geofence=False,
            marked_via="legacy_api",
        )
        return jsonify(payload), status_code
    except Exception as e:
        traceback.print_exc()
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/attendance/today", methods=["GET"])
def today_attendance():
    try:
        snapshot = get_today_snapshot()
        return jsonify(snapshot)
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


@app.route("/api/attendance/history", methods=["GET"])
def history():
    try:
        with get_db() as conn:
            rows = conn.execute(
                "SELECT date, COUNT(*) as count FROM attendance GROUP BY date ORDER BY date DESC LIMIT 30"
            ).fetchall()
        return jsonify([dict(r) for r in rows])
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500


# ---------------------------------------------------------------------------
# New public / user API routes
# ---------------------------------------------------------------------------
@app.route("/api/public/config", methods=["GET"])
def public_config():
    return jsonify(get_public_config())


@app.route("/api/user/scan", methods=["POST"])
def user_scan():
    try:
        payload, status_code = identify_and_mark(
            enforce_geofence=True,
            marked_via="user_portal",
        )
        if payload.get("status") == "recognised":
            payload["confirmation_url"] = url_for(
                "user_confirmation",
                person_id=payload["person_id"],
                already="1" if payload.get("already_marked") else "0",
            )
        return jsonify(payload), status_code
    except Exception as e:
        traceback.print_exc()
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/user/history", methods=["GET"])
def user_history():
    query = request.args.get("query", "").strip()
    if not query:
        return jsonify({"query": "", "results": []})

    with get_db() as conn:
        people = conn.execute(
            """
            SELECT person_id, name, role, created_at
            FROM persons
            WHERE person_id = ? COLLATE NOCASE
               OR name = ? COLLATE NOCASE
               OR name LIKE ? COLLATE NOCASE
            ORDER BY
                CASE
                    WHEN person_id = ? COLLATE NOCASE THEN 0
                    WHEN name = ? COLLATE NOCASE THEN 1
                    ELSE 2
                END,
                name ASC
            LIMIT 10
            """,
            (query, query, f"%{query}%", query, query),
        ).fetchall()

        results = []
        today = date.today().isoformat()
        for person in people:
            attendance_rows = conn.execute(
                """
                SELECT date, timestamp, status, confidence, marked_via, location_status
                FROM attendance
                WHERE person_id = ?
                ORDER BY timestamp DESC, id DESC
                LIMIT 60
                """,
                (person["person_id"],),
            ).fetchall()

            results.append(
                {
                    "person": dict(person),
                    "today_present": any(row["date"] == today for row in attendance_rows),
                    "history": [dict(row) for row in attendance_rows],
                }
            )

    return jsonify({"query": query, "results": results})


# ---------------------------------------------------------------------------
# New admin API routes
# ---------------------------------------------------------------------------
@app.route("/api/admin/register", methods=["POST"])
@admin_api_required
def admin_register():
    payload, status_code = handle_register_request()
    return jsonify(payload), status_code


@app.route("/api/admin/overview", methods=["GET"])
@admin_api_required
def admin_overview():
    snapshot = get_today_snapshot()
    snapshot["aws_connected"] = face_svc is not None
    snapshot["aws_error"] = aws_error
    snapshot["real_ip"] = get_real_ip()
    snapshot["site_name"] = ATTENDANCE_SITE_NAME
    snapshot["geofence_enabled"] = geofence_enabled()
    return jsonify(snapshot)


@app.route("/api/admin/records", methods=["GET"])
@admin_api_required
def admin_records():
    records = fetch_attendance_records(
        query=request.args.get("query", "").strip(),
        person_id=request.args.get("person_id", "").strip(),
        date_from=request.args.get("date_from", "").strip(),
        date_to=request.args.get("date_to", "").strip(),
    )
    return jsonify({"records": records, "count": len(records)})


@app.route("/api/admin/export.csv", methods=["GET"])
@admin_api_required
def admin_export_csv():
    records = fetch_attendance_records(
        query=request.args.get("query", "").strip(),
        person_id=request.args.get("person_id", "").strip(),
        date_from=request.args.get("date_from", "").strip(),
        date_to=request.args.get("date_to", "").strip(),
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "person_id",
            "name",
            "date",
            "timestamp",
            "status",
            "confidence",
            "marked_via",
            "source_ip",
            "location_status",
            "latitude",
            "longitude",
            "location_accuracy",
        ]
    )

    for row in records:
        writer.writerow(
            [
                row.get("id", ""),
                row.get("person_id", ""),
                row.get("name", ""),
                row.get("date", ""),
                row.get("timestamp", ""),
                row.get("status", ""),
                row.get("confidence", ""),
                row.get("marked_via", ""),
                row.get("source_ip", ""),
                row.get("location_status", ""),
                row.get("latitude", ""),
                row.get("longitude", ""),
                row.get("location_accuracy", ""),
            ]
        )

    csv_payload = buffer.getvalue()
    filename = f"attendance_export_{date.today().isoformat()}.csv"
    return Response(
        csv_payload,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/api/admin/persons/<person_id>", methods=["DELETE"])
@admin_api_required
def admin_delete_person(person_id):
    with get_db() as conn:
        person = conn.execute(
            "SELECT person_id, name, face_id FROM persons WHERE person_id = ?",
            (person_id,),
        ).fetchone()

    if not person:
        return jsonify({"error": "Person not found"}), 404

    aws_deleted = False
    aws_delete_error = None
    face_id = person["face_id"]
    if face_id and face_svc:
        try:
            response = face_svc.client.delete_faces(
                CollectionId=face_svc.COLLECTION_ID,
                FaceIds=[face_id],
            )
            aws_deleted = face_id in response.get("DeletedFaces", [])
        except Exception as exc:
            aws_delete_error = str(exc)
            traceback.print_exc()

    with get_db() as conn:
        conn.execute("DELETE FROM persons WHERE person_id = ?", (person_id,))

    return jsonify(
        {
            "success": True,
            "person_id": person["person_id"],
            "name": person["name"],
            "aws_deleted": aws_deleted,
            "aws_delete_error": aws_delete_error,
            "message": f"Deleted {person['name']} from registered persons.",
        }
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("Server running at http://localhost:5000")
    if geofence_enabled():
        print(
            f"📍  Geofence enabled for {ATTENDANCE_SITE_NAME} "
            f"({GEOFENCE_RADIUS_METERS}m radius)"
        )
    else:
        print("📍  Geofence disabled (set ATTENDANCE_LATITUDE / LONGITUDE in .env to enable)")
    app.run(debug=False, host="0.0.0.0", port=5000)
