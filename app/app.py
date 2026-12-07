"""OraRaksha Flask application."""
import os
import re
import shutil
import time
from datetime import datetime, timedelta
from functools import wraps

from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from flask_migrate import Migrate
from sqlalchemy import text
from werkzeug.exceptions import NotFound
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

try:
    from werkzeug.security import safe_join
except ImportError:  # older werkzeug
    from werkzeug.utils import safe_join

import config
import tasks
from models import Project, User, db

# --------------------------------------------------------------------------------------
# App setup
# --------------------------------------------------------------------------------------


def _secret():
    if config.SECRET_KEY:
        return config.SECRET_KEY
    p = os.path.join(config.DATA_DIR, ".secret_key")
    try:
        return open(p).read().strip()
    except OSError:
        return os.urandom(32).hex()


app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
os.makedirs(os.path.join(config.DATA_DIR, "db"), exist_ok=True)
os.makedirs(os.path.join(config.DATA_DIR, ".tmp"), exist_ok=True)
os.makedirs(config.MEDIA_ROOT, exist_ok=True)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL") or "sqlite:///" + os.path.join(config.DATA_DIR, "db", "app.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = _secret()
app.config["UPLOAD_FOLDER"] = config.MEDIA_ROOT
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024 * 1024
app.config["SESSION_COOKIE_NAME"] = "oraraksha_session"
app.config["SESSION_COOKIE_PATH"] = f"{config.BASE_PATH}/" if config.BASE_PATH else "/"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = config.SESSION_COOKIE_SECURE
db.init_app(app)
migrate = Migrate(app, db)
with app.app_context():
    db.create_all()

wsgi_app = DispatcherMiddleware(NotFound(), {config.BASE_PATH: app}) if config.BASE_PATH else app

ALLOWED_ANALYSES = ("somatic_paired", "somatic_tumoronly")  # germline kept in tasks.py for v2
ANALYSIS_LABELS = {"somatic_paired": "Somatic paired (tumor + matched normal)",
                   "somatic_tumoronly": "Somatic tumor-only",
                   "germline": "Germline"}
BUSY = tasks.BUSY_STATES
STAGES = [("fastqc", "FastQC"), ("multiqc", "MultiQC"), ("trimming", "Trimming"), ("alignment", "Alignment"),
          ("qc", "Post-alignment QC (MapInsights)"), ("calling", "Variant calling"), ("annotation", "Annotation")]

DEMO_SAMPLESHEET = "tumor_id\tnormal_id\nP1_T\tP1_N\nP2_T\tP2_N\n"
DEMO_PATIENTS = "sample_id\tpatient_name\nP1_T\tPatient One\nP2_T\tPatient Two\n"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")


@app.template_filter("ist")
def ist_filter(dt):
    if not dt:
        return ""
    return (dt + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M IST")


@app.context_processor
def inject_globals():
    if session.get("is_admin"):
        home, name, role = url_for("admin_dashboard"), config.ADMIN_USERNAME, "Administrator"
    elif session.get("username"):
        home, name, role = url_for("projects", username=session["username"]), session["username"], "Researcher"
    else:
        home, name, role = url_for("index"), None, None
    return {"home_url": home, "portal_name": config.PORTAL_NAME, "current_name": name, "current_role": role}


# --------------------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------------------
def login_required(f):
    @wraps(f)
    def wrapper(*a, **k):
        if not (session.get("is_admin") or session.get("user_id")):
            flash("Please log in first.", "warning")
            return redirect(url_for("user_login"))
        return f(*a, **k)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **k):
        if not session.get("is_admin"):
            flash("Administrator login required.", "warning")
            return redirect(url_for("admin_login"))
        return f(*a, **k)
    return wrapper


def get_owner_or_403(username):
    """Return the User whose pages are requested; admin may access all."""
    user = User.query.filter_by(username=username).first()
    if not user:
        abort(404)
    if session.get("is_admin"):
        return user
    if session.get("user_id") != user.id:
        abort(403)
    return user


def get_project_or_404(username, pid):
    user = get_owner_or_403(username)
    proj = db.session.get(Project, pid)
    if not proj or proj.user_id != user.id:
        abort(404)
    return user, proj


# --------------------------------------------------------------------------------------
# Files / outputs
# --------------------------------------------------------------------------------------
def project_folder_path(username, proj):
    return os.path.join(config.MEDIA_ROOT, username, "project_%d_%s" % (proj.id, secure_filename(proj.name or "project") or "project"))


def allowed_file(name):
    n = name.lower()
    return any(n.endswith("." + e) for e in config.ALLOWED_EXTENSIONS)


def list_project_files(project_dir):
    if not os.path.isdir(project_dir):
        return []
    out = []
    for f in sorted(os.listdir(project_dir)):
        p = os.path.join(project_dir, f)
        if os.path.isfile(p) and not f.startswith(".") and f != "pipeline.log":
            out.append({"name": f, "size_mb": round(os.path.getsize(p) / 1048576.0, 2)})
    return out


def classify_outputs(project_dir):
    keys = ["fastqc", "multiqc", "bams", "qc", "vcf_raw", "vcf_filtered", "annovar", "annovar_filtered", "reports"]
    res = {k: [] for k in keys}
    if not project_dir or not os.path.isdir(project_dir):
        return res
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in files:
            if fn.startswith("."):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, project_dir).replace(os.sep, "/")
            parts = rel.split("/")
            top = parts[0] if len(parts) > 1 else ""
            low = fn.lower()
            if low.endswith("_annotated.hg38_subset.csv") or low.endswith(".annovar_in.vcf"):
                continue
            if top == "mapinsights":
                if low.endswith((".html", ".zip")):
                    res["qc"].append(rel)
                continue
            if top == "reports":
                if low.endswith(".pdf"):
                    res["reports"].append(rel)
                continue
            if low.endswith("_annotated.hg38_exonic_splicing_rare.csv"):
                res["annovar_filtered"].append(rel)
            elif top == "annovar" and low.endswith(".vcf"):
                res["annovar"].append(rel)
            elif low.endswith("_fastqc.html") or low.endswith("_fastqc.zip"):
                res["fastqc"].append(rel)
            elif top == "multiqc" and low.endswith(".html"):
                res["multiqc"].append(rel)
            elif low.endswith((".bam", ".bai")):
                res["bams"].append(rel)
            elif low.endswith((".vcf", ".vcf.gz")):
                if "filtered" in low and "unfiltered" not in low:
                    res["vcf_filtered"].append(rel)
                else:
                    res["vcf_raw"].append(rel)
            elif low.endswith(("_annotated.csv", ".avinput", ".hg38_multianno.csv")):
                res["annovar"].append(rel)
    return {k: sorted(v) for k, v in res.items()}


def samplesheet_status(proj):
    """Return (state, message). state: not_paired|missing|bad_format|pending|mismatch|ok"""
    if proj.analysis_mode != "somatic_paired":
        return "not_paired", ""
    path = os.path.join(proj.directory, "samplesheet.tsv")
    if not os.path.exists(path):
        return "missing", "Please upload a samplesheet (tumor_id, normal_id) before starting."
    rows, err = tasks.parse_samplesheet(open(path, encoding="utf-8", errors="replace").read())
    if err:
        return "bad_format", "Improper samplesheet: %s" % err
    ids = tasks.fastq_sample_ids(proj.directory)
    if not ids:
        return "pending", "Samplesheet saved. Upload the FASTQ files to complete the check."
    msg = tasks.check_pairs_against_fastq(rows, ids)
    if msg:
        return "mismatch", msg
    return "ok", "Samplesheet matches the uploaded FASTQ files."


def append_log(proj, line):
    try:
        os.makedirs(proj.directory, exist_ok=True)
        tasks.log(os.path.join(proj.directory, "pipeline.log"), line)
    except OSError:
        pass


# --------------------------------------------------------------------------------------
# Health & public pages
# --------------------------------------------------------------------------------------
@app.route("/health")
@app.route("/api/health")
def health():
    db.session.execute(text("SELECT 1"))
    return jsonify({"status": "ok", "service": "oraraksha"}), 200


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/demo/samplesheet.tsv")
def demo_samplesheet():
    return Response(DEMO_SAMPLESHEET, mimetype="text/tab-separated-values",
                    headers={"Content-Disposition": "attachment; filename=samplesheet.tsv"})


@app.route("/demo/patients.tsv")
def demo_patients():
    return Response(DEMO_PATIENTS, mimetype="text/tab-separated-values",
                    headers={"Content-Disposition": "attachment; filename=patients.tsv"})


# --------------------------------------------------------------------------------------
# Admin
# --------------------------------------------------------------------------------------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if config.verify_admin_password(request.form.get("password", "")):
            session.clear()
            session["admin_id"] = 1
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))
        flash("Incorrect password.", "danger")
    return render_template("admin_login.html", admin_username=config.ADMIN_USERNAME)


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    users = []
    for u in User.query.order_by(User.created_at).all():
        projs = Project.query.filter_by(user_id=u.id).all()
        users.append({"user": u, "count": len(projs), "open": sum(1 for p in projs if p.status in BUSY)})
    logs = []
    for p in Project.query.order_by(Project.created_at.desc()).all():
        lp = os.path.join(p.directory or "", "pipeline.log")
        if p.directory and os.path.exists(lp):
            logs.append({"project": p, "username": p.user.username if p.user else "?",
                         "analysis": ANALYSIS_LABELS.get(p.analysis_mode, p.analysis_mode),
                         "size_kb": round(os.path.getsize(lp) / 1024.0, 1)})
    return render_template("admin_dashboard.html", users=users, logs=logs)


@app.route("/admin/users/<int:uid>/delete", methods=["POST"])
@admin_required
def admin_delete_user(uid):
    user = db.session.get(User, uid)
    if not user:
        abort(404)
    if any(p.status in BUSY for p in user.projects):
        flash("This user has a running or queued analysis. Stop it first.", "danger")
        return redirect(url_for("admin_dashboard"))
    shutil.rmtree(os.path.join(config.MEDIA_ROOT, user.username), ignore_errors=True)
    db.session.delete(user)
    db.session.commit()
    flash("User deleted.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/projects/<int:pid>/log")
@admin_required
def admin_project_log(pid):
    proj = db.session.get(Project, pid)
    if not proj or not proj.directory:
        abort(404)
    lp = os.path.join(proj.directory, "pipeline.log")
    if not os.path.exists(lp):
        abort(404)
    if request.args.get("download"):
        return send_file(lp, mimetype="text/plain", as_attachment=True,
                         download_name="project_%d_pipeline.log" % pid)
    size = os.path.getsize(lp)
    with open(lp, "rb") as f:
        if size > 2 * 1024 * 1024:
            f.seek(size - 2 * 1024 * 1024)
        data = f.read()
    return Response(data, mimetype="text/plain; charset=utf-8")


# --------------------------------------------------------------------------------------
# Researcher auth
# --------------------------------------------------------------------------------------
@app.route("/user/register", methods=["GET", "POST"])
def user_register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        pw1 = request.form.get("password", "")
        pw2 = request.form.get("password2", "")
        error = None
        if not USERNAME_RE.match(username):
            error = "User id must be 3-40 characters: letters, digits, dot, dash or underscore."
        elif username.lower() == config.ADMIN_USERNAME.lower():
            error = "This user id is reserved."
        elif len(pw1) < 6:
            error = "Password must be at least 6 characters."
        elif pw1 != pw2:
            error = "The two passwords do not match."
        elif User.query.filter(db.func.lower(User.username) == username.lower()).first():
            error = "This user id is already taken."
        if error:
            flash(error, "danger")
            return render_template("user_register.html", username=username)
        u = User(username=username, password_hash=generate_password_hash(pw1), email="", verified=True)
        db.session.add(u)
        db.session.commit()
        flash("Registration complete. Please log in.", "success")
        return redirect(url_for("user_login"))
    return render_template("user_register.html", username="")


@app.route("/user/login", methods=["GET", "POST"])
def user_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        u = User.query.filter_by(username=username).first()
        if u and check_password_hash(u.password_hash or "", request.form.get("password", "")):
            session.clear()
            session["user_id"] = u.id
            session["username"] = u.username
            return redirect(url_for("projects", username=u.username))
        flash("Incorrect user id or password.", "danger")
    return render_template("user_login.html")


@app.route("/user/logout")
def user_logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------------------
# Projects
# --------------------------------------------------------------------------------------
@app.route("/<username>/projects")
@login_required
def projects(username):
    user = get_owner_or_403(username)
    plist = Project.query.filter_by(user_id=user.id).order_by(Project.created_at.desc()).all()
    return render_template("projects.html", owner=user, projects=plist, labels=ANALYSIS_LABELS)


@app.route("/<username>/projects/new", methods=["GET", "POST"])
@login_required
def new_project(username):
    user = get_owner_or_403(username)
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        mode = request.form.get("analysis_mode", "")
        if not name:
            flash("Please enter a project name.", "danger")
        elif mode not in ALLOWED_ANALYSES:
            flash("Please choose an analysis type.", "danger")
        else:
            proj = Project(name=name, analysis_mode=mode, total_samples=0, user_id=user.id, status="created")
            db.session.add(proj)
            db.session.commit()
            proj.directory = project_folder_path(user.username, proj)
            os.makedirs(proj.directory, exist_ok=True)
            db.session.commit()
            flash("Project created. Upload your files to continue.", "success")
            return redirect(url_for("upload", username=username, pid=proj.id))
    return render_template("new_project.html", owner=user)


@app.route("/<username>/projects/<int:pid>")
@login_required
def project_view(username, pid):
    user, proj = get_project_or_404(username, pid)
    outputs = classify_outputs(proj.directory)
    state, msg = samplesheet_status(proj)
    return render_template("project.html", owner=user, project=proj, outputs=outputs, stages=STAGES,
                           labels=ANALYSIS_LABELS, busy=proj.status in BUSY, ss_state=state, ss_msg=msg,
                           folder=os.path.basename(proj.directory or ""))


@app.route("/<username>/projects/<int:pid>/upload", methods=["GET", "POST"])
@login_required
def upload(username, pid):
    user, proj = get_project_or_404(username, pid)
    if proj.status in BUSY:
        flash("The analysis is running; uploads are disabled until it finishes.", "warning")
        return redirect(url_for("project_view", username=username, pid=pid))
    os.makedirs(proj.directory, exist_ok=True)
    paired = proj.analysis_mode == "somatic_paired"
    if request.method == "POST":
        saved, problems = [], []
        bed = request.files.get("bed")
        if bed and bed.filename:
            fn = secure_filename(bed.filename)
            if fn.lower().endswith(".bed"):
                bed.save(os.path.join(proj.directory, fn))
                proj.bed_file = fn
                saved.append(fn)
            else:
                problems.append("The target file must be a .bed file.")
        for f in request.files.getlist("fastqs"):
            if not f or not f.filename:
                continue
            fn = secure_filename(f.filename)
            if not fn or not allowed_file(fn):
                problems.append("File type not allowed: %s" % f.filename)
                continue
            f.save(os.path.join(proj.directory, fn))
            saved.append(fn)
        db.session.commit()
        ss = request.files.get("samplesheet")
        if paired and ss and ss.filename:
            raw = ss.read().decode("utf-8", errors="replace")
            rows, err = tasks.parse_samplesheet(raw)
            if err:
                flash("Improper samplesheet: %s" % err, "danger")
            else:
                with open(os.path.join(proj.directory, "samplesheet.tsv"), "w", encoding="utf-8") as fh:
                    fh.write(tasks.normalized_text(("tumor_id", "normal_id"), rows))
                saved.append("samplesheet.tsv")
        pt = request.files.get("patients")
        if pt and pt.filename:
            raw = pt.read().decode("utf-8", errors="replace")
            rows, err = tasks.parse_patients(raw)
            if err:
                flash("Improper patients file: %s" % err, "danger")
            else:
                with open(os.path.join(proj.directory, "patients.tsv"), "w", encoding="utf-8") as fh:
                    fh.write(tasks.normalized_text(("sample_id", "patient_name"), rows))
                saved.append("patients.tsv")
        for pmsg in problems:
            flash(pmsg, "warning")
        if saved:
            flash("Uploaded: %s" % ", ".join(saved), "success")
        if paired:
            state, msg = samplesheet_status(proj)
            if state in ("bad_format", "mismatch"):
                flash(msg, "danger")
                return redirect(url_for("upload", username=username, pid=pid))
            if state == "pending":
                flash(msg, "info")
        return redirect(url_for("upload", username=username, pid=pid))
    state, msg = samplesheet_status(proj)
    return render_template("upload.html", owner=user, project=proj, files=list_project_files(proj.directory),
                           paired=paired, fastq_ids=tasks.fastq_sample_ids(proj.directory),
                           ss_state=state, ss_msg=msg)


@app.route("/<username>/projects/<int:pid>/start", methods=["POST"])
@login_required
def start_project(username, pid):
    user, proj = get_project_or_404(username, pid)
    back = redirect(url_for("project_view", username=username, pid=pid))
    if proj.status in BUSY:
        flash("This project is already running.", "warning")
        return back
    if not tasks.list_fastqs(proj.directory):
        flash("Please upload FASTQ files before starting.", "danger")
        return back
    if proj.analysis_mode == "somatic_paired":
        state, msg = samplesheet_status(proj)
        if state != "ok":
            flash({"missing": "Upload a samplesheet before starting the paired analysis.",
                   "bad_format": msg, "pending": "Upload FASTQ files that match the samplesheet first.",
                   "mismatch": msg}.get(state, msg), "danger")
            return back
    proj.status = "queued"
    proj.stage = "queued"
    proj.error_message = None
    db.session.commit()
    tasks.clear_stop(proj.directory)
    try:
        res = tasks.run_project_pipeline.delay(proj.id)
        tasks.write_task_id(proj.directory, res.id)
    except Exception as e:  # noqa
        proj.status = "error"
        proj.error_message = "Could not queue the analysis: %s" % e
        db.session.commit()
        flash("Could not start the analysis. Is Redis / Celery running? (%s)" % e, "danger")
        return back
    flash("Analysis queued.", "success")
    return back


@app.route("/<username>/projects/<int:pid>/stop", methods=["POST"])
@login_required
def stop_project(username, pid):
    user, proj = get_project_or_404(username, pid)
    back = redirect(url_for("project_view", username=username, pid=pid))
    if proj.status not in ("queued", "running"):
        flash("There is no running analysis to stop.", "info")
        return back
    was_queued = proj.status == "queued"
    proj.status = "stopping"
    db.session.commit()
    tasks.request_stop(proj.directory)
    limit = 5 if was_queued else 90
    t0 = time.time()
    while time.time() - t0 < limit:
        time.sleep(1)
        db.session.expire_all()
        p = db.session.get(Project, pid)
        if p.status != "stopping":
            break
    db.session.expire_all()
    proj = db.session.get(Project, pid)
    if proj.status == "stopping":
        tasks.kill_running_commands(proj.directory)
        tasks.reset_project_outputs(proj.directory)
        tasks.clear_stop(proj.directory)
        proj.status = "created"
        proj.stage = None
        proj.error_message = None
        db.session.commit()
    append_log(proj, "Analysis stopped by user; outputs removed, uploads kept.")
    flash("Analysis stopped. Nothing from that run was saved; your uploaded files are kept.", "info")
    return back


@app.route("/<username>/projects/<int:pid>/delete", methods=["POST"])
@login_required
def delete_project(username, pid):
    user, proj = get_project_or_404(username, pid)
    if proj.status in BUSY:
        flash("Stop the analysis before deleting the project.", "danger")
        return redirect(url_for("project_view", username=username, pid=pid))
    if proj.directory:
        shutil.rmtree(proj.directory, ignore_errors=True)
    db.session.delete(proj)
    db.session.commit()
    flash("Project deleted.", "success")
    return redirect(url_for("projects", username=username))


@app.route("/<username>/delete", methods=["POST"])
@login_required
def delete_account(username):
    user = get_owner_or_403(username)
    if any(p.status in BUSY for p in user.projects):
        flash("Stop running analyses before deleting the account.", "danger")
        return redirect(url_for("projects", username=username))
    shutil.rmtree(os.path.join(config.MEDIA_ROOT, user.username), ignore_errors=True)
    db.session.delete(user)
    db.session.commit()
    was_admin = session.get("is_admin")
    if not was_admin:
        session.clear()
        flash("Your account and files were deleted.", "info")
        return redirect(url_for("index"))
    flash("User deleted.", "success")
    return redirect(url_for("admin_dashboard"))


# --------------------------------------------------------------------------------------
# API + downloads
# --------------------------------------------------------------------------------------
@app.route("/api/project_status/<int:pid>")
@login_required
def api_project_status(pid):
    proj = db.session.get(Project, pid)
    if not proj:
        abort(404)
    if not session.get("is_admin") and proj.user_id != session.get("user_id"):
        abort(403)
    return jsonify({"status": proj.status, "stage": proj.stage, "outputs": classify_outputs(proj.directory)})


@app.route("/download/<project_folder>/<path:filename>")
@login_required
def download(project_folder, filename):
    m = re.match(r"^project_(\d+)_", project_folder)
    if not m:
        abort(404)
    proj = db.session.get(Project, int(m.group(1)))
    if not proj or not proj.directory or os.path.basename(proj.directory) != project_folder:
        abort(404)
    if not session.get("is_admin") and proj.user_id != session.get("user_id"):
        abort(403)
    base = os.path.realpath(proj.directory)
    full = safe_join(base, filename)
    if full is None:
        abort(404)
    full = os.path.realpath(full)
    upload_root = os.path.realpath(app.config["UPLOAD_FOLDER"])
    if not full.startswith(base + os.sep) or not full.startswith(upload_root + os.sep):
        abort(404)
    name = os.path.basename(full)
    if name.endswith("_annotated.hg38_subset.csv"):
        abort(404)
    if name == "pipeline.log" and not session.get("is_admin"):
        abort(403)
    if not os.path.isfile(full):
        abort(404)
    return send_file(full, as_attachment=True)


if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT)
