"""Execution runner bridging Web Celery workers and Standalone local Snakemake runs."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

from oraraksha_workflow_core.progress_hook import STAGES_ORDER, stage_for_rule, stage_pct

from app.config import settings
from app.db.models import JobEvent, JobRun, Project
from app.db.session import SessionLocal
from app.services.events import event_bus
from app.services.runners import select_runner
from app.services.runners.base import pid_matches_project
from app.services.standalone import apply_retention_policy, compute_workflow_state, load_run_chain_events
from app.services.storage import BUSY_STATES, reset_project_outputs

logger = logging.getLogger(__name__)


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
            proj.progress_pct = max(proj.progress_pct, stage_pct(stage))
        db.commit()
        db.refresh(ev)
        wf_state = None
        if proj is not None:
            run_obj = db.get(JobRun, job_run_id)
            all_events = load_run_chain_events(db, project_id, run_obj)
            wf_state = compute_workflow_state(
                project_dir=proj.directory,
                analysis_mode=proj.analysis_mode,
                project_status=proj.status,
                retention_policy=proj.retention_policy,
                events=all_events,
                active_run_id=job_run_id,
                run_started_at=run_obj.started_at if run_obj else None,
                run_finished_at=run_obj.finished_at if run_obj else None,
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

    return select_runner().wrap_snakemake_command(snakemake_args, workflow_dir)


def prepare_project_dir(project_dir: str, mode: str) -> tuple[Path, Path, Path]:
    """Create directories, clear stale locks/stop-flags, and reset outputs on fresh runs."""
    Path(project_dir).mkdir(parents=True, exist_ok=True)
    stop_p = _stop_flag(project_dir)
    if stop_p.exists():
        stop_p.unlink(missing_ok=True)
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
    return stop_p, logfile, stage_logs_dir


def build_sandboxed_env() -> dict[str, str]:
    """Build subprocess environment with writable HOME/XDG/MPL dirs for read-only containers."""
    env = os.environ.copy()
    cache_root = env.get("TMPDIR") or "/tmp"
    os.makedirs(cache_root, exist_ok=True)
    env.setdefault("JAVA_TOOL_OPTIONS", f"-Xmx{settings.java_max_heap} -Djava.io.tmpdir={cache_root}")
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
    return env


def stream_snakemake_output(
    proc: subprocess.Popen[str],
    cmd: list[str],
    logfile: Path,
    stage_logs_dir: Path,
    project_id: int,
    job_run_id: int,
) -> int:
    """Tee Snakemake stdout to pipeline.log, per-stage logs, and ORARAKSHA_EVENT bus."""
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
                    ev_stage = stage_for_rule(ev.get("rule", ""), ev.get("stage", "running"))
                    active_stage = ev_stage
                    _record_event(
                        project_id,
                        job_run_id,
                        ev_stage,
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
                    mapped = stage_for_rule(rname)
                    if mapped:
                        active_stage = mapped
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
        return proc.wait()


def finalize_job(
    project_id: int,
    job_run_id: int,
    project_dir: str,
    retention_policy: str,
    rc: int,
    stopped: bool,
) -> str:
    """Apply retention on clean completion and persist terminal Project/JobRun status."""
    if rc == 0 and not stopped:
        apply_retention_policy(project_dir, retention_policy)

    final_state = "error"
    msg = f"Snakemake exited with code {rc}. See pipeline.log."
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
                proj.error_message = msg
                run.status = "error"
            db.commit()

    _record_event(project_id, job_run_id, "done" if rc == 0 and not stopped else "error", "project", "snakemake", final_state, msg)
    return final_state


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

    stop_p, logfile, stage_logs_dir = prepare_project_dir(project_dir, mode)
    cmd = build_snakemake_command(project_dir, analysis_mode, project_name, bed_file, mode)
    _record_event(project_id, job_run_id, "fastqc", "project", "snakemake", "running", f"Starting Snakemake ({mode})")

    rc = -1
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=build_sandboxed_env(),
        cwd=project_dir,
        start_new_session=(os.name == "posix"),
    )
    _pid_file(project_dir).write_text(str(proc.pid), encoding="utf-8")
    try:
        rc = stream_snakemake_output(proc, cmd, logfile, stage_logs_dir, project_id, job_run_id)
    finally:
        _pid_file(project_dir).unlink(missing_ok=True)

    stopped = stop_p.exists()
    stop_p.unlink(missing_ok=True)
    return finalize_job(project_id, job_run_id, project_dir, retention_policy, rc, stopped)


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


def _active_celery_task_ids() -> set[str]:
    if settings.runner_mode != "celery":
        return set()
    try:
        from app.worker.celery_app import celery_app

        insp = celery_app.control.inspect(timeout=1.0)
        active = insp.active() or {}
        reserved = insp.reserved() or {}
        ids: set[str] = set()
        for bucket in (active, reserved):
            for tasks in bucket.values():
                for task in tasks or []:
                    if tid := task.get("id"):
                        ids.add(str(tid))
        return ids
    except Exception:
        return set()


def reconcile_stale_runs() -> int:
    """Mark projects stuck in active states with no live PID/Celery task as errored on startup."""
    reconciled = 0
    active_tasks: set[str] | None = None
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        stuck = db.query(Project).filter(Project.status.in_(BUSY_STATES)).all()
        for proj in stuck:
            pf = _pid_file(proj.directory)
            pid_alive = False
            if pf.is_file():
                try:
                    pid = int(pf.read_text(encoding="utf-8").strip())
                    pid_alive = pid_matches_project(pid, proj.directory)
                except (OSError, ValueError):
                    pid_alive = False
            if pid_alive:
                continue

            latest_run = (
                db.query(JobRun).filter(JobRun.project_id == proj.id).order_by(JobRun.id.desc()).first()
            )
            if settings.runner_mode == "celery" and latest_run and latest_run.celery_task_id:
                if active_tasks is None:
                    active_tasks = _active_celery_task_ids()
                if latest_run.celery_task_id in active_tasks:
                    continue

            proj.status = "error"
            proj.error_message = "Previous run was interrupted (worker/service restarted). You can resume or start fresh."
            if latest_run and latest_run.status in BUSY_STATES:
                latest_run.status = "error"
                latest_run.finished_at = now
            pf.unlink(missing_ok=True)
            _stop_flag(proj.directory).unlink(missing_ok=True)
            reconciled += 1
        if reconciled:
            db.commit()
            logger.warning("Reconciled %d stale project run(s) on startup", reconciled)
    return reconciled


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
            select_runner().stop_process(pid, project_dir)
        except Exception:
            pass
