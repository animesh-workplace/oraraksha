"""Execution runner bridging Web Celery workers and Standalone local Snakemake runs."""
from __future__ import annotations

import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.db.models import JobEvent, JobRun, Project
from app.db.session import SessionLocal
from app.services.events import event_bus
from app.services.standalone import apply_retention_policy, compute_workflow_state
from app.services.storage import reset_project_outputs

STAGES_ORDER = ["fastqc", "multiqc", "trimming", "alignment", "qc", "calling", "annotation"]


def _stage_pct(stage: str) -> int:
    if stage not in STAGES_ORDER:
        return 0
    return int(((STAGES_ORDER.index(stage) + 1) / len(STAGES_ORDER)) * 95)


def _record_event(
    project_id: int,
    job_run_id: int,
    stage: str,
    sample_id: str,
    rule_name: str,
    state: str,
    message: str = "",
) -> None:
    with SessionLocal() as db:
        ev = JobEvent(
            job_run_id=job_run_id,
            stage=stage,
            sample_id=sample_id,
            rule_name=rule_name,
            state=state,
            message=message,
        )
        db.add(ev)
        proj = db.get(Project, project_id)
        if proj is not None and stage in STAGES_ORDER:
            proj.current_stage = stage
            proj.progress_pct = max(proj.progress_pct, _stage_pct(stage))
        db.commit()
        db.refresh(ev)
        wf_state = None
        if proj is not None:
            all_events = (
                db.query(JobEvent).filter(JobEvent.job_run_id == job_run_id).order_by(JobEvent.id.asc()).all()
            )
            wf_state = compute_workflow_state(
                project_dir=proj.directory,
                analysis_mode=proj.analysis_mode,
                project_status=proj.status,
                retention_policy=proj.retention_policy,
                events=all_events,
            )
        payload = {
            "type": "event",
            "id": ev.id,
            "job_run_id": job_run_id,
            "project_id": project_id,
            "stage": stage,
            "sample_id": sample_id,
            "rule_name": rule_name,
            "state": state,
            "message": message,
            "progress_pct": proj.progress_pct if proj else 0,
            "project_status": proj.status if proj else "running",
            "created_at": ev.created_at.isoformat(),
            "workflow_state": wf_state,
        }
    event_bus.publish_sync(project_id, payload)


def _stop_flag(project_dir: str) -> Path:
    return Path(project_dir) / ".stop_requested"


def _pid_file(project_dir: str) -> Path:
    return Path(project_dir) / ".snakemake_pid"


def build_snakemake_command(project_dir: str, analysis_mode: str, project_name: str, bed_file: str | None, mode: str) -> list[str]:
    workflow_dir = Path(settings.workflow_dir)
    snakefile = workflow_dir / "Snakefile"
    profile_dir = workflow_dir / "config" / "profiles" / "local"
    cfg_args = [
        f"project_dir={project_dir}",
        f"resources_dir={settings.resources_dir}",
        f"analysis_mode={analysis_mode}",
        f"project_name={project_name}",
        f"bed_file={bed_file or ''}",
        f"threads={settings.threads}",
        f"java_max_heap={settings.java_max_heap}",
    ]
    snakemake_args = [
        "snakemake",
        "--snakefile",
        str(snakefile),
        "--profile",
        str(profile_dir),
        "--cores",
        str(settings.threads),
        "--directory",
        project_dir,
        "--config",
        *cfg_args,
    ]
    if mode == "fresh":
        snakemake_args.append("--forceall")

    if shutil.which("snakemake"):
        return snakemake_args

    pixi_bin = shutil.which("pixi")
    if platform.system().lower() == "windows":
        wsl = shutil.which("wsl") or shutil.which("wsl.exe")
        if wsl:
            joined = " ".join(shlex.quote(a) for a in snakemake_args)
            return [wsl, "bash", "-lc", f"pixi run --manifest-path {shlex.quote(str(workflow_dir / 'pixi.toml'))} {joined}"]
    if pixi_bin:
        return [pixi_bin, "run", "--manifest-path", str(workflow_dir / "pixi.toml"), *snakemake_args]
    return snakemake_args


def execute_snakemake_job(project_id: int, job_run_id: int, mode: str = "fresh") -> str:
    with SessionLocal() as db:
        proj = db.get(Project, project_id)
        run = db.get(JobRun, job_run_id)
        if not proj or not run:
            return "missing"
        project_dir = proj.directory
        analysis_mode = proj.analysis_mode
        project_name = proj.name
        bed_file = proj.bed_file
        retention_policy = proj.retention_policy or "keep_final_and_bams"
        proj.status = "running"
        proj.error_message = None
        if mode == "fresh":
            proj.progress_pct = 0
            proj.current_stage = "fastqc"
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        db.commit()

    Path(project_dir).mkdir(parents=True, exist_ok=True)
    stop_p = _stop_flag(project_dir)
    if stop_p.exists():
        stop_p.unlink(missing_ok=True)
    # Clear stale Snakemake locks left by a prior crash or kill signal before starting/resuming
    locks_dir = Path(project_dir) / ".snakemake" / "locks"
    if locks_dir.is_dir():
        for lock_file in locks_dir.iterdir():
            if lock_file.is_file():
                lock_file.unlink(missing_ok=True)
    if mode == "fresh":
        reset_project_outputs(project_dir)

    logfile = Path(project_dir) / "pipeline.log"
    stage_logs_dir = Path(project_dir) / "logs"
    stage_logs_dir.mkdir(parents=True, exist_ok=True)
    cmd = build_snakemake_command(project_dir, analysis_mode, project_name, bed_file, mode)
    _record_event(project_id, job_run_id, "fastqc", "project", "snakemake", "running", f"Starting Snakemake ({mode})")

    env = os.environ.copy()
    env.setdefault("JAVA_TOOL_OPTIONS", f"-Xmx{settings.java_max_heap}")
    cache_root = env.get("TMPDIR") or "/tmp"
    home_dir = env.get("HOME", "")
    if not home_dir or not os.access(home_dir, os.W_OK):
        fallback_home = os.path.join(cache_root, "oraraksha-home")
        os.makedirs(fallback_home, exist_ok=True)
        env["HOME"] = fallback_home
        home_dir = fallback_home
    for env_key, subdir in (
        ("XDG_CACHE_HOME", ".cache"),
        ("XDG_CONFIG_HOME", ".config"),
        ("XDG_DATA_HOME", ".local/share"),
        ("MPLCONFIGDIR", ".matplotlib"),
    ):
        existing = env.get(env_key, "")
        if not existing or not os.access(existing, os.W_OK):
            target_dir = os.path.join(home_dir, subdir)
            os.makedirs(target_dir, exist_ok=True)
            env[env_key] = target_dir

    popen_kwargs: dict[str, object] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "env": env,
        "cwd": project_dir,
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True

    rc = -1
    proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[arg-type]
    _pid_file(project_dir).write_text(str(proc.pid), encoding="utf-8")

    try:
        active_stage = "fastqc"
        with open(logfile, "a", encoding="utf-8") as log_fh:
            log_fh.write(f"[{datetime.now(timezone.utc).isoformat()}] CMD: {' '.join(cmd)}\n")
            assert proc.stdout is not None
            for line in proc.stdout:
                log_fh.write(line)
                log_fh.flush()
                stripped = line.strip()
                if stripped.startswith("ORARAKSHA_EVENT "):
                    try:
                        ev = json.loads(stripped[len("ORARAKSHA_EVENT ") :])
                        ev_stage = "report" if ev.get("rule") == "patient_pdf" else ev.get("stage", "running")
                        active_stage = ev_stage
                        _record_event(
                            project_id,
                            job_run_id,
                            ev.get("stage", "running"),
                            ev.get("sample", "project"),
                            ev.get("rule", ""),
                            ev.get("state", "running"),
                            ev.get("message", ""),
                        )
                    except json.JSONDecodeError:
                        pass
                else:
                    if stripped.startswith("localrule ") and stripped.endswith(":"):
                        rname = stripped[len("localrule ") : -1].strip()
                        rule_to_stage = {
                            "fastqc": "fastqc",
                            "multiqc": "multiqc",
                            "trim_pe": "trimming",
                            "bwa_align": "alignment",
                            "mapinsights_qc": "qc",
                            "mutect2_paired": "calling",
                            "mutect2_tumoronly": "calling",
                            "germline_calling": "calling",
                            "annovar_annotate": "annotation",
                            "filter_and_csv": "annotation",
                            "patient_pdf": "report",
                        }
                        if rname in rule_to_stage:
                            active_stage = rule_to_stage[rname]
                    try:
                        with open(stage_logs_dir / f"{active_stage}.log", "a", encoding="utf-8") as sfh:
                            sfh.write(line)
                    except OSError:
                        pass
                    if stripped:
                        event_bus.publish_sync(
                            project_id,
                            {"type": "log", "stage": active_stage, "line": stripped},
                        )
            rc = proc.wait()
    finally:
        _pid_file(project_dir).unlink(missing_ok=True)

    stopped = stop_p.exists()
    stop_p.unlink(missing_ok=True)
    if rc == 0 and not stopped:
        apply_retention_policy(project_dir, retention_policy)

    with SessionLocal() as db:
        proj = db.get(Project, project_id)
        run = db.get(JobRun, job_run_id)
        if proj and run:
            run.finished_at = datetime.now(timezone.utc)
            if stopped:
                proj.status = "stopped"
                run.status = "stopped"
                final_state = "stopped"
                msg = "Analysis stopped by user."
            elif rc == 0:
                proj.status = "finished"
                proj.current_stage = "done"
                proj.progress_pct = 100
                run.status = "finished"
                final_state = "finished"
                msg = "Pipeline finished successfully."
            else:
                proj.status = "error"
                proj.error_message = f"Snakemake exited with code {rc}. See pipeline.log."
                run.status = "error"
                final_state = "error"
                msg = proj.error_message
            db.commit()

    _record_event(project_id, job_run_id, "done" if rc == 0 else "error", "project", "snakemake", final_state, msg)
    return final_state


def enqueue_project_pipeline(project_id: int, job_run_id: int, mode: str = "fresh") -> str | None:
    if settings.runner_mode == "celery":
        from app.worker.tasks import run_project_pipeline

        res = run_project_pipeline.delay(project_id, job_run_id, mode)
        return str(res.id)

    t = threading.Thread(
        target=execute_snakemake_job,
        args=(project_id, job_run_id, mode),
        daemon=True,
        name=f"oraraksha-job-{project_id}",
    )
    t.start()
    return f"local-{job_run_id}"


def request_stop_project(project_dir: str, task_id: str | None = None) -> None:
    if project_dir:
        Path(project_dir).mkdir(parents=True, exist_ok=True)
        _stop_flag(project_dir).write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")

    if settings.runner_mode == "celery" and task_id:
        try:
            from app.worker.celery_app import celery_app

            celery_app.control.revoke(task_id, terminate=False)
        except Exception:
            pass

    pf = _pid_file(project_dir)
    if pf.exists():
        try:
            pid = int(pf.read_text(encoding="utf-8").strip())
            if os.name == "posix":
                os.killpg(pid, signal.SIGTERM)
            else:
                os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
