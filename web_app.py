from __future__ import annotations

import argparse
import atexit
import csv
import signal
from urllib.parse import urlsplit
import base64
import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
import os
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, send_file
from PIL import Image, UnidentifiedImageError

try:
    from waitress import serve
except ImportError:  # Flask's test client can still validate the application.
    serve = None

from agribot_controller import AgribotController
from camera_worker import CameraWorker
from chat_advisor import FarmerChatAdvisor
from greenhouse_classifier import GreenhouseClassifier
from inspection_store import InspectionStore
from sensor_manager import SensorMonitor
from workflow import GreenhouseWorkflow
from robot_controller import RobotController
from robot_hardware import HardwareUnavailable


MAX_UPLOAD_BYTES = 12 * 1024 * 1024
PACKAGE_ROOT = Path(__file__).resolve().parent
classifier = GreenhouseClassifier(num_threads=4)
workflow = GreenhouseWorkflow(classifier)
store = InspectionStore(Path(os.environ.get("GREENHOUSE_DB_PATH", PACKAGE_ROOT / "data" / "inspections.sqlite3")))
sensor_monitor = SensorMonitor(on_reading=store.record_sensor)
sensor_monitor.start()
agribot = AgribotController(event_logger=store.record_agribot_event)
camera_worker = CameraWorker(workflow)
chat_advisor = FarmerChatAdvisor()
# Leaf photos are kept so farmers can see what the robot saw. Set
# SAVE_CAPTURE_IMAGES=0 to keep only the SHA-256 fingerprint (old behaviour).
CAPTURE_DIR = Path(os.environ.get("CAPTURE_IMAGE_DIR", PACKAGE_ROOT / "data" / "captures"))
SAVE_CAPTURES = os.environ.get("SAVE_CAPTURE_IMAGES", "1") == "1"
inference_lock = threading.Lock()
chat_rate_lock = threading.Lock()
chat_requests: dict[str, deque[float]] = defaultdict(deque)
chat_requests_per_minute = max(1, int(os.environ.get("CHAT_REQUESTS_PER_MINUTE", "12")))
app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES, MAX_FORM_MEMORY_SIZE=256_000, MAX_FORM_PARTS=10)

# Shared style for the two printable pages (leaf report and patrol report).
PRINT_STYLE = """
:root{color-scheme:light;--green:#176b3a;--pale:#edf7f0;--ink:#183026;--warn:#a85b00;--muted:#5c6f65;--line:#dde8e1}
*{box-sizing:border-box}body{margin:0;background:#f3f6f4;color:var(--ink);font:15px/1.45 system-ui,sans-serif}
main{width:min(1000px,96vw);margin:.8rem auto}.top{display:flex;gap:.8rem;margin-bottom:.6rem;font-weight:600}.top a{color:var(--green)}
.card{background:#fff;border:1px solid var(--line);border-radius:6px;padding:.85rem .95rem;margin-bottom:.6rem}
h1{margin:.1rem 0 .4rem;font-size:1.5rem}h2{margin:.2rem 0 .5rem;font-size:1.15rem}h3{margin:.6rem 0 .25rem;font-size:1rem}p{margin:.3rem 0}ul{margin:.2rem 0;padding-left:1.2rem}
.muted{color:var(--muted)}code{overflow-wrap:anywhere}
.button{display:inline-block;border-radius:4px;padding:.45rem .8rem;color:#fff;background:var(--green);font-weight:700;text-decoration:none}
.warning{border-left:4px solid var(--warn);padding:.5rem .7rem;background:#fff8ee}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:.45rem;margin:.5rem 0}.stat{background:var(--pale);padding:.45rem .6rem;border-radius:4px}.stat strong{display:block;font-size:1.3rem}
table{width:100%;border-collapse:collapse;font-size:.88rem}th,td{text-align:left;padding:.4rem .5rem;border-bottom:1px solid var(--line);vertical-align:top}.scroll{overflow-x:auto}
@media(max-width:700px){.stats{grid-template-columns:repeat(2,1fr)}}
@media print{.no-print{display:none}body{background:#fff}.card{border:0;padding:.4rem 0}}
"""


def read_uploaded_image() -> tuple[Image.Image, str]:
    upload = request.files.get("image")
    if upload is None or not upload.filename:
        raise ValueError("Choose an image before submitting.")
    data = upload.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        raise ValueError("The uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("The uploaded image is larger than 12 MB.")
    try:
        with Image.open(io.BytesIO(data)) as candidate:
            candidate.verify()
        with Image.open(io.BytesIO(data)) as candidate:
            image = candidate.convert("RGB")
            image.load()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError("The upload is not a valid JPG, PNG or WebP image.") from exc
    return image, hashlib.sha256(data).hexdigest()


def image_fingerprint(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return hashlib.sha256(buffer.getvalue()).hexdigest()


def preview_data_url(image: Image.Image) -> str:
    preview = image.copy()
    preview.thumbnail((640, 640), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    preview.save(buffer, format="JPEG", quality=88, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def run_and_log(
    image: Image.Image,
    image_hash: str,
    *,
    source: str,
    sample_id: str | None,
    expert_label: str | None,
    mission_id: str | None = None,
    station_index: int | None = None,
) -> tuple[dict, str]:
    label = (expert_label or "").strip()
    if label and label not in classifier.classes:
        raise ValueError("The supplied expert label is not one of the supported classes.")
    sensors = sensor_monitor.latest().as_dict()
    with inference_lock:
        result = workflow.process(image, sensor_snapshot=sensors, allow_gemini=False)
    inspection_id = store.record(
        source=source,
        sample_id=sample_id,
        image_sha256=image_hash,
        workflow=result,
        expert_label=label,
        model_sha256=classifier.model_sha256,
        runtime=classifier.runtime_name,
        mission_id=mission_id, station_index=station_index,
    )
    save_capture(image, inspection_id, result, mission_id)
    return result, inspection_id


def save_capture(image: Image.Image, inspection_id: str, result: dict, mission_id: str | None) -> None:
    """Save the analysed frame (with the leaf box drawn) as data/captures/<folder>/<id>.jpg."""
    if not SAVE_CAPTURES:
        return
    try:
        from PIL import ImageDraw
        folder = CAPTURE_DIR / (f"tour_{mission_id}" if mission_id else time.strftime("%Y-%m-%d"))
        folder.mkdir(parents=True, exist_ok=True)
        frame = image.convert("RGB").copy()
        frame.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        bbox = (result.get("leaf") or {}).get("bbox")
        if bbox:
            sx, sy = frame.width / image.width, frame.height / image.height
            box = [bbox[0] * sx, bbox[1] * sy, bbox[2] * sx, bbox[3] * sy]
            colour = (200, 40, 40) if result.get("disease_detected") else (40, 170, 70)
            ImageDraw.Draw(frame).rectangle(box, outline=colour, width=max(2, frame.width // 200))
        path = folder / f"{inspection_id}.jpg"
        frame.save(path, format="JPEG", quality=88)
        store.attach_image(inspection_id, str(path.relative_to(CAPTURE_DIR)))
    except Exception as exc:  # a full SD card must not break the inspection itself
        print(f"Could not save capture image for {inspection_id}: {exc}")


def image_url(row: dict) -> str | None:
    return f"/captures/{row['id']}.jpg" if row.get("image_path") else None


def capture_for_tour(mission_id, station_index):
    image = camera_worker.latest_image()
    result, inspection_id = run_and_log(image, image_fingerprint(image), source="autopilot_camera",
                                        sample_id=f"Stop {station_index}", expert_label=None,
                                        mission_id=mission_id, station_index=station_index)
    robot.announce_result(result)
    return inspection_id


store.recover_missions()
robot = RobotController(Path(os.environ.get("ROBOT_CONFIG_PATH", PACKAGE_ROOT / "robot_config.json")), camera_worker, capture_for_tour, store)
atexit.register(sensor_monitor.stop)
atexit.register(camera_worker.stop)
atexit.register(robot.close)

def shutdown_signal(signum, _frame):
    robot.close()
    camera_worker.stop()
    raise SystemExit(128 + signum)

if threading.current_thread() is threading.main_thread():
    signal.signal(signal.SIGTERM, shutdown_signal)


@app.before_request
def same_origin_writes():
    if request.method not in {"POST", "PUT", "DELETE", "PATCH"}: return None
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        return jsonify(error="Use the dashboard on this device to make changes."), 403
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return jsonify(error="Cross-site requests are not allowed."), 403
    if request.path.startswith('/api/robot') and request.headers.get('X-Greenhouse-Control') != '1':
        return jsonify(error="Use the robot control panel."), 403
    if request.path.startswith(('/api/inspections/', '/api/retention')) and request.headers.get('X-Greenhouse-Control') != '1':
        return jsonify(error="Use the Agribot app to delete reports."), 403


APP_VERSION = "agribot-app-24"


@app.get('/')
@app.get('/app')
def web_app_page():
    return render_template('app.html', version=APP_VERSION)


# Addresses of the removed old pages, kept so saved bookmarks open the app.
@app.get('/classic')
@app.get('/dashboard')
@app.get('/camera')
@app.get('/upload')
@app.get('/history')
def old_page_redirect():
    return redirect('/', code=301)


def json_object():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict): raise ValueError('Send a JSON object.')
    return payload


@app.get('/api/camera/status')
def api_camera_status():
    return jsonify(camera_worker.status())


@app.post('/api/camera/start')
def api_camera_start():
    if os.environ.get('ENABLE_CAMERA_STREAM', '1') != '1':
        return jsonify(error='Camera is turned off in this setup (ENABLE_CAMERA_STREAM=0).'), 503
    camera_worker.start()
    return jsonify(camera_worker.status())


@app.post('/api/camera/capture')
def api_camera_capture():
    try:
        data = json_object()
        with robot.manual_capture():
            image = camera_worker.latest_image()
            result, inspection_id = run_and_log(image, image_fingerprint(image), source='camera_capture',
                                                sample_id=str(data.get('sample_id', ''))[:80], expert_label=None)
        robot.announce_result(result)
        row = store.get(inspection_id) or {}
        return jsonify(workflow=result, inspection_id=inspection_id, preview=preview_data_url(image), image_url=image_url(row))
    except (ValueError, RuntimeError) as exc:
        return jsonify(error=str(exc)), 409 if isinstance(exc, HardwareUnavailable) else 503


@app.get('/api/inspections/<inspection_id>')
def api_inspection(inspection_id):
    row = store.get(inspection_id)
    if row is None: return jsonify(error='Inspection not found.'), 404
    return jsonify({**row, 'image_url': image_url(row)})


# ------------------------------------------------------------ deleting reports
# Auto-delete is off (0 days) until someone turns it on in the app.
RETENTION_PATH = Path(os.environ.get("RETENTION_CONFIG_PATH", store.path.parent / "retention.json"))
MAX_RETENTION_DAYS = 3650
retention_lock = threading.Lock()
retention_state = {"last_run_utc": None, "last_deleted": 0}


def retention_days() -> int:
    try:
        days = int(json.loads(RETENTION_PATH.read_text()).get("days", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0
    return days if 0 < days <= MAX_RETENTION_DAYS else 0


def save_retention_days(days: int) -> None:
    RETENTION_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = RETENTION_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps({"days": days, "changed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}))
    temporary.replace(RETENTION_PATH)


def retention_cutoff(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def remove_capture_files(rows) -> None:
    """Delete saved leaf photos (only inside CAPTURE_DIR) and any folder left empty."""
    root = CAPTURE_DIR.resolve()
    for row in rows:
        if not row.get("image_path"):
            continue
        path = (CAPTURE_DIR / row["image_path"]).resolve()
        if root not in path.parents:
            continue
        try:
            path.unlink(missing_ok=True)
            if path.parent != root and not any(path.parent.iterdir()):
                path.parent.rmdir()
        except OSError as exc:
            print(f"Could not remove capture image {path}: {exc}")


def log_deletion(action: str, message: str, inspection_id: str | None = None) -> None:
    store.record_agribot_event(created_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               inspection_id=inspection_id, action=action, status="done", message=message)


def run_retention() -> int:
    """Delete reports older than the auto-delete period; returns how many were removed."""
    with retention_lock:
        days = retention_days()
        deleted = 0
        if days:
            rows = store.delete_older_than(retention_cutoff(days))
            remove_capture_files(rows)
            deleted = len(rows)
            if deleted:
                log_deletion("auto_delete", f"Deleted {deleted} leaf reports older than {days} days")
        retention_state.update(last_run_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"), last_deleted=deleted)
        return deleted


def _retention_loop() -> None:
    while True:
        try:
            run_retention()
        except Exception as exc:  # never stop the web service because of clean-up
            print(f"Auto-delete failed: {exc}")
        time.sleep(3600)


threading.Thread(target=_retention_loop, name="auto-delete", daemon=True).start()


@app.post('/api/inspections/<inspection_id>/delete')
def api_delete_inspection(inspection_id):
    row = store.delete(inspection_id)
    if row is None:
        return jsonify(error="That report no longer exists."), 404
    remove_capture_files([row])
    log_deletion("delete_inspection", "Leaf report deleted from the app", inspection_id)
    return jsonify(deleted=inspection_id)


@app.get('/api/retention')
def api_retention():
    days = retention_days()
    preview = request.args.get('preview', type=int)
    data = {"days": days, "options": [0, 7, 30], "max_days": MAX_RETENTION_DAYS, **retention_state}
    if preview and 0 < preview <= MAX_RETENTION_DAYS:
        data["would_delete"] = store.count_older_than(retention_cutoff(preview))
    return jsonify(data)


@app.post('/api/retention')
def api_set_retention():
    try:
        days = int(json_object().get("days"))
    except (TypeError, ValueError):
        return jsonify(error="Choose a number of days."), 400
    if not 0 <= days <= MAX_RETENTION_DAYS:
        return jsonify(error=f"Choose between 1 and {MAX_RETENTION_DAYS} days, or Off."), 400
    save_retention_days(days)
    log_deletion("auto_delete_setting", f"Auto-delete set to {days} days" if days else "Auto-delete turned off")
    deleted = run_retention()
    return jsonify(days=retention_days(), deleted_now=deleted, **retention_state)


@app.get('/captures/<inspection_id>.jpg')
def capture_image(inspection_id):
    row = store.get(inspection_id)
    if row is None or not row.get('image_path'): abort(404)
    path = (CAPTURE_DIR / row['image_path']).resolve()
    if CAPTURE_DIR.resolve() not in path.parents or not path.is_file(): abort(404)
    return send_file(path, mimetype='image/jpeg', max_age=0)


FARMER_KINDS = {
    'disease': ('Possible disease', 'রোগের সম্ভাবনা'),
    'healthy': ('Healthy', 'সুস্থ'),
    'review': ('Retake / check', 'আবার ছবি তুলুন'),
}
MISSION_LABELS = {'running': ('Running', 'চলছে'), 'completed_limit': ('Completed', 'সম্পন্ন'), 'stopped': ('Stopped', 'থামানো হয়েছে'),
                  'interrupted': ('Interrupted', 'বাধা পেয়েছে'), 'emergency_stopped': ('Emergency stop', 'জরুরি বন্ধ')}
# Farm report text as (English, Bangla). {name} marks are filled in the template.
FARMER_TEXT = {
    'title': ('Farm report', 'খামার রিপোর্ট'),
    'open_app': ('Open Agribot App', 'Agribot অ্যাপ খুলুন'),
    'open_app_title': ('Open the Agribot app', 'Agribot অ্যাপ খুলুন'),
    'robot_status': ('Robot status', 'রোবটের অবস্থা'),
    'lang_label': ('Language: English. Switch to Bangla', 'ভাষা: বাংলা। ইংরেজিতে দেখুন'),
    'none_title': ('No leaves checked yet', 'এখনও কোনো পাতা পরীক্ষা হয়নি'),
    'none_text': ('Start a patrol or take a leaf photo in the Agribot app.', 'Agribot অ্যাপে টহল শুরু করুন বা পাতার ছবি তুলুন।'),
    'sick_one': ('{n} leaf may be diseased', '{n}টি পাতায় রোগের সম্ভাবনা'),
    'sick_many': ('{n} leaves may be diseased', '{n}টি পাতায় রোগের সম্ভাবনা'),
    'sick_text': ('Check these plants and ask an expert before any treatment.', 'গাছগুলো দেখুন এবং কোনো চিকিৎসার আগে বিশেষজ্ঞের পরামর্শ নিন।'),
    'ok_title': ('Recent leaves look healthy', 'সাম্প্রতিক পাতাগুলো সুস্থ দেখাচ্ছে'),
    'ok_text': ('Keep checking regularly.', 'নিয়মিত পরীক্ষা চালিয়ে যান।'),
    'filter': ('Filter leaves', 'পাতা বাছাই'),
    'checked': ('Checked', 'পরীক্ষিত'), 'disease': ('Possible disease', 'রোগের সম্ভাবনা'), 'healthy': ('Healthy', 'সুস্থ'), 'retake': ('Retake', 'আবার ছবি'),
    'attention': ('Needs attention', 'নজর দিন'),
    'no_photo': ('No photo', 'ছবি নেই'), 'leaf_photo': ('Leaf photo, {name}', 'পাতার ছবি, {name}'),
    'sure': ('{p}% sure', '{p}% নিশ্চিত'),
    'first_step': ('First step:', 'প্রথম পদক্ষেপ:'),
    'now': ('Now:', 'এখন:'),
    'now_text': ('mark this plant and look at the leaves nearby. Do not spray before an expert confirms.',
                 'গাছটি চিহ্নিত করুন এবং আশেপাশের পাতাগুলো দেখুন। বিশেষজ্ঞ নিশ্চিত না করা পর্যন্ত স্প্রে করবেন না।'),
    'what_do': ('What should I do?', 'কী করব?'), 'full_report': ('Full report', 'পুরো রিপোর্ট'),
    'latest_patrol': ('Latest patrol', 'শেষ টহল'),
    'leaves_checked': ('{n} leaves checked', '{n}টি পাতা পরীক্ষিত'), 'possible_n': ('{n} possible disease', '{n}টিতে রোগের সম্ভাবনা'),
    'printable': ('Printable patrol report →', 'প্রিন্টযোগ্য টহল রিপোর্ট →'),
    'no_patrols': ('No patrols yet.', 'এখনও টহল হয়নি।'),
    'greenhouse': ('Greenhouse', 'গ্রিনহাউস'), 'air': ('Air', 'বাতাস'), 'humidity': ('Humidity', 'আর্দ্রতা'), 'soil': ('Soil', 'মাটি'),
    'no_sensors': ('No greenhouse sensors connected yet.', 'গ্রিনহাউস সেন্সর এখনও লাগানো হয়নি।'),
    'all_checks': ('All checks', 'সব পরীক্ষা'), 'retake_check': ('Retake / check', 'আবার ছবি তুলুন'), 'show_all': ('Show all', 'সব দেখুন'),
    'nothing': ('Nothing here yet.', 'এখানে এখনও কিছু নেই।'),
    'note': ('These results help you decide. They are not a final diagnosis. Confirm disease with a crop expert before any treatment. The robot never sprays.',
             'এই ফলাফল সিদ্ধান্ত নিতে সাহায্য করে, এটি চূড়ান্ত রোগ নির্ণয় নয়। কোনো চিকিৎসার আগে কৃষি বিশেষজ্ঞের সাথে রোগ নিশ্চিত করুন। রোবট কখনও স্প্রে করে না।'),
    'open_app_btn': ('Open Agribot app', 'Agribot অ্যাপ খুলুন'), 'download': ('Download all (CSV)', 'সব ডাউনলোড (CSV)'),
    'updated': ('Updated {u} · refreshes every minute · {n} checks saved', 'হালনাগাদ {u} · প্রতি মিনিটে রিফ্রেশ হয় · {n}টি পরীক্ষা সংরক্ষিত'),
}
# Bangla plant and disease names, keyed by the classifier's English display name (same terms as the approved knowledge base).
DISPLAY_NAMES_BN = {
    'Bell pepper — Bacterial spot': 'ক্যাপসিকাম — ব্যাকটেরিয়াল স্পট',
    'Bell pepper — healthy': 'ক্যাপসিকাম — সুস্থ',
    'Strawberry — Leaf scorch': 'স্ট্রবেরি — লিফ স্কর্চ (পাতা পোড়া)',
    'Strawberry — healthy': 'স্ট্রবেরি — সুস্থ',
    'Tomato — Bacterial spot': 'টমেটো — ব্যাকটেরিয়াল স্পট',
    'Tomato — Early blight': 'টমেটো — আগাম ধসা',
    'Tomato — Late blight': 'টমেটো — নাবি ধসা',
    'Tomato — Leaf Mold': 'টমেটো — লিফ মোল্ড',
    'Tomato — Yellow leaf curl virus': 'টমেটো — পাতা কোঁকড়ানো ভাইরাস',
    'Tomato — healthy': 'টমেটো — সুস্থ',
    'No accepted classification': 'গ্রহণযোগ্য ফল নেই',
}
BN_DIGITS = str.maketrans('0123456789', '০১২৩৪৫৬৭৮৯')
BN_MONTHS = ('জানুয়ারি', 'ফেব্রুয়ারি', 'মার্চ', 'এপ্রিল', 'মে', 'জুন', 'জুলাই', 'আগস্ট', 'সেপ্টেম্বর', 'অক্টোবর', 'নভেম্বর', 'ডিসেম্বর')


def farmer_language():
    """Chosen language: ?lang= (saved as a cookie), then the agribot_lang cookie, then the browser's languages."""
    asked = request.args.get('lang')
    if asked in ('en', 'bn'):
        return asked
    saved = request.cookies.get('agribot_lang')
    if saved in ('en', 'bn'):
        return saved
    return request.accept_languages.best_match(['en', 'bn'], default='en') or 'en'


def _clock(when, bn):
    text = when.strftime('%-I:%M %p')
    return text.replace('AM', 'এএম').replace('PM', 'পিএম').translate(BN_DIGITS) if bn else text


def _local_time(value):
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).astimezone()
    except (TypeError, ValueError):
        return None


def _farmer_row(row, today, bn=False):
    kind = 'healthy' if row.get('route') == 'healthy_monitor' else ('disease' if row.get('disease_detected') else 'review')
    when = _local_time(row.get('created_at_utc'))
    first_step = ''
    try:
        advice = json.loads(row.get('treatment_json') or 'null') or {}
        # Built-in placeholder advice (no approved source matched) is not shown as a farmer step.
        if kind == 'disease' and advice.get('source') not in (None, 'rag_required', 'healthy_guardrail', 'expert_review'):
            first_step = next(iter(advice.get('organic') or advice.get('monitoring') or []), '')
    except (TypeError, ValueError, AttributeError):
        first_step = ''
    if when is None:
        day = 'আগে' if bn else 'Earlier'
    elif when.date() == today:
        day = 'আজ' if bn else 'Today'
    elif (today - when.date()).days == 1:
        day = 'গতকাল' if bn else 'Yesterday'
    elif bn:
        day = f"{when.day} {BN_MONTHS[when.month - 1]} {when.year}".translate(BN_DIGITS)
    else:
        day = when.strftime('%-d %B %Y')
    place = row.get('sample_id') or ''  # only a plant or place name someone typed; no capture-source label
    name = row.get('display_name') or ''
    if bn:
        name = DISPLAY_NAMES_BN.get(name, name)
    return {**row, 'image_url': image_url(row), 'name': name, 'kind': kind, 'kind_label': FARMER_KINDS[kind][1 if bn else 0],
            'time': _clock(when, bn) if when else '', 'day': day, 'place': place, 'first_step': first_step,
            'percent': round(float(row.get('confidence') or 0) * 100)}


@app.get('/farmer')
def farmer_page():
    lang = farmer_language()
    bn = lang == 'bn'
    pick = 1 if bn else 0
    show = request.args.get('show', 'all')
    if show not in ('all', 'disease', 'healthy', 'review'):
        show = 'all'
    now = datetime.now().astimezone()
    rows = [_farmer_row(row, now.date(), bn) for row in store.recent(80)]
    counts = {kind: sum(1 for row in rows if row['kind'] == kind) for kind in FARMER_KINDS}
    groups = []
    for row in (r for r in rows if show == 'all' or r['kind'] == show):
        if not groups or groups[-1]['day'] != row['day']:
            groups.append({'day': row['day'], 'rows': []})
        groups[-1]['rows'].append(row)
    mission = None
    missions = store.missions()
    if missions:
        latest = missions[0]
        when = _local_time(latest.get('created_at_utc'))
        label = MISSION_LABELS.get(latest.get('status'))
        if when is None:
            when_text = ''
        elif bn:
            when_text = f"{when.day} {BN_MONTHS[when.month - 1]}, ".translate(BN_DIGITS) + _clock(when, True)
        else:
            when_text = when.strftime('%-d %b, %-I:%M %p')
        mission = {**latest, 'label': label[pick] if label else str(latest.get('status')).replace('_', ' ').capitalize(), 'when': when_text}
    status = robot.status()
    if status.get('emergency_stopped'):
        robot_state = ('bad', ('Emergency stop', 'জরুরি বন্ধ')[pick])
    elif status.get('mode') in ('following', 'driving', 'positioning', 'inspecting') and status.get('mission_id'):
        robot_state = ('busy', (f"On patrol · stop {status.get('station')}", f"টহলে · স্টপ {status.get('station')}")[pick])
    elif status.get('hardware_ready'):
        robot_state = ('ok', ('Ready', 'প্রস্তুত')[pick])
    else:
        robot_state = ('warn', ('Not driving', 'চলছে না')[pick])
    page = render_template('farmer.html', version=APP_VERSION, lang=lang, other_lang='en' if bn else 'bn',
                           t={key: value[pick] for key, value in FARMER_TEXT.items()},
                           show=show, groups=groups, counts=counts, total=len(rows),
                           attention=[row for row in rows if row['kind'] == 'disease'][:4], mission=mission,
                           sensors=sensor_monitor.latest().as_dict(), robot_state=robot_state,
                           updated=_clock(now, bn), all_time=store.summary())
    response = app.make_response(page)
    if request.args.get('lang') in ('en', 'bn'):
        response.set_cookie('agribot_lang', lang, max_age=365 * 24 * 3600, samesite='Lax')
    return response


@app.get('/manifest.webmanifest')
def web_manifest():
    return app.response_class(render_template('manifest.webmanifest'), mimetype='application/manifest+json')


@app.get('/api/robot/status')
def api_robot_status():
    return jsonify(robot.status())


@app.post('/api/robot/<operation>')
def api_robot_operation(operation):
    try:
        data = json_object()
        client = data.get('client_id', '')
        if operation == 'command' and type(data.get('sequence')) is not int: raise ValueError('A command sequence is required.')
        if operation == 'command': result = robot.manual(str(data.get('action', '')), client, data.get('sequence'))
        elif operation == 'heartbeat': result = robot.heartbeat(client)
        elif operation == 'tour/start':
            if os.environ.get('ENABLE_CAMERA_STREAM', '1') == '1': camera_worker.wait_ready()
            result = robot.start_tour(client)
        elif operation == 'tour/stop': result = robot.stop('Tour ended by operator')
        else: return jsonify(error='Unknown control operation.'), 404
        return jsonify(result)
    except (ValueError, RuntimeError) as exc:
        return jsonify(error=str(exc), robot=robot.status()), 409 if isinstance(exc, RuntimeError) else 400


@app.post('/api/robot/tour/start')
def api_tour_start(): return api_robot_operation('tour/start')


@app.post('/api/robot/tour/stop')
def api_tour_stop(): return api_robot_operation('tour/stop')


@app.get('/api/missions')
def api_missions(): return jsonify(missions=store.missions())


@app.get('/api/missions/<mission_id>')
def api_mission(mission_id):
    mission = store.mission(mission_id)
    if mission is None: return jsonify(error='Tour not found.'), 404
    for row in mission['inspections']: row['image_url'] = image_url(row)
    return jsonify(mission)


@app.get('/missions/<mission_id>')
def mission_report(mission_id):
    mission = store.mission(mission_id)
    if mission is None: abort(404)
    for row in mission['inspections']: row['image_url'] = image_url(row)
    return render_template('mission.html', style=PRINT_STYLE, mission=mission)


@app.get('/api/missions/<mission_id>/csv')
def mission_csv(mission_id):
    mission = store.mission(mission_id)
    if mission is None: abort(404)
    output = io.StringIO()
    fields = ['station_index','created_at_utc','id','display_name','confidence','route','disease_detected','image_path']
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    writer.writerows(mission['inspections'])
    return Response(output.getvalue(), mimetype='text/csv', headers={'Content-Disposition':'attachment; filename=greenhouse_tour.csv'})


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'"
    return response


@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="The uploaded image is larger than 12 MB."), 413


@app.get("/camera/stream")
def camera_stream():
    if os.environ.get("ENABLE_CAMERA_STREAM", "1") != "1":
        abort(503, "Camera stream is disabled")
    try:
        frames = camera_worker.stream()
        return Response(frames, mimetype="multipart/x-mixed-replace; boundary=frame")
    except RuntimeError as exc:
        return jsonify(error=str(exc)), 503


@app.get("/report/<inspection_id>")
def report(inspection_id: str):
    row = store.get(inspection_id)
    if row is None:
        abort(404)
    return render_template('report.html', style=PRINT_STYLE, row=row, workflow=row["workflow"])


@app.get("/history.csv")
def history_csv():
    return Response(store.csv_text(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=greenhouse_inspections.csv"})


@app.get("/health")
def health():
    return jsonify(
        status="ok", runtime=classifier.runtime_name, model_sha256=classifier.model_sha256,
        classes=len(classifier.classes), inspections=store.summary()["total"],
        sensors=sensor_monitor.latest().as_dict(), camera=camera_worker.status(), agribot=agribot.status(),
        gemini_enabled=workflow.gemini.enabled, chat=chat_advisor.status(), robot=robot.status(),
    )


@app.post("/api/predict")
def api_predict():
    try:
        image, image_hash = read_uploaded_image()
        result, inspection_id = run_and_log(
            image, image_hash, source="api_upload",
            sample_id=request.form.get("sample_id"), expert_label=request.form.get("expert_label"),
        )
        return jsonify(**result, inspection_id=inspection_id)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


@app.get("/api/sensors")
def api_sensors():
    return jsonify(current=sensor_monitor.latest().as_dict(), history=store.recent_sensors(120))


@app.get("/api/rag/status")
def api_rag_status():
    return jsonify(chat_advisor.knowledge_base.status())


@app.post("/api/rag/reload")
def api_rag_reload():
    chat_advisor.knowledge_base.reload()
    return jsonify(chat_advisor.knowledge_base.status())


@app.get("/api/history")
def api_history():
    rows = [{**row, "image_url": image_url(row)} for row in store.recent(request.args.get("limit", 100, type=int))]
    return jsonify(summary=store.summary(), inspections=rows)


def chat_rate_allowed(client_address: str) -> bool:
    now = time.monotonic()
    with chat_rate_lock:
        entries = chat_requests[client_address]
        while entries and now - entries[0] > 60:
            entries.popleft()
        if len(entries) >= chat_requests_per_minute:
            return False
        entries.append(now)
        return True


@app.post("/api/chat")
def api_chat():
    if not request.is_json:
        return jsonify(error="Send a JSON request."), 415
    client_address = request.remote_addr or "unknown"
    if not chat_rate_allowed(client_address):
        return jsonify(error="Too many chat requests. Wait one minute and try again."), 429
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Send a JSON object."), 400
    inspection_id = str(payload.get("inspection_id", "")).strip()
    row = store.get(inspection_id) if inspection_id else None
    if inspection_id and row is None:
        return jsonify(error="That inspection is no longer available. Choose General chat or another report."), 404
    try:
        answer = chat_advisor.answer(
            inspection_id=inspection_id,
            workflow=(row.get("workflow") or {}) if row else {},
            message=str(payload.get("message", "")),
            language=str(payload.get("language", "auto")),
            history=payload.get("history") if isinstance(payload.get("history"), list) else [],
        )
        return jsonify(answer)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the greenhouse camera, upload, sensor, and report workflow.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if serve is None:
        raise RuntimeError("waitress is required to serve the application; run ./install.sh")
    print(f"Serving greenhouse workflow on http://{args.host}:{args.port}")
    serve(app, host=args.host, port=args.port, threads=8, max_request_body_size=MAX_UPLOAD_BYTES)


if __name__ == "__main__":
    main()
