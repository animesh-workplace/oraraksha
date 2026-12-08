"""Project CRUD, file inventory, and demo template downloads."""
from __future__ import annotations

import os
import shutil

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select

from app.auth.deps import AuthPrincipal, CurrentUserDep, DbDep
from app.db.models import Project, User
from app.schemas.project import (
    ProjectCreate,
    ProjectDetail,
    ProjectFileItem,
    ProjectSummary,
    SamplesheetStatus,
)
from app.services.storage import (
    BUSY_STATES,
    classify_outputs,
    list_project_files,
    project_fastq_ids,
    project_folder_path,
    samplesheet_status,
)
import sys
from pathlib import Path
from app.config import settings

WORKFLOW_SCRIPTS = Path(settings.workflow_dir) / "scripts"
if str(WORKFLOW_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(WORKFLOW_SCRIPTS))

from samplesheet import detect_pairs, list_fastqs, pair_sample_id, read_rows  # noqa: E402

router = APIRouter(prefix="/projects", tags=["projects"])

DEMO_SAMPLESHEET = "tumor_id\tnormal_id\nP1_T\tP1_N\nP2_T\tP2_N\n"
DEMO_PATIENTS = "sample_id\tpatient_name\nP1_T\tPatient One\nP2_T\tPatient Two\n"


def get_owned_project(db: DbDep, principal: AuthPrincipal, pid: int) -> Project:
    proj = db.get(Project, pid)
    if proj is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if not principal.is_admin and proj.user_id != principal.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return proj


@router.get("/demos/samplesheet.tsv")
def demo_samplesheet() -> Response:
    return Response(
        content=DEMO_SAMPLESHEET,
        media_type="text/tab-separated-values",
        headers={"Content-Disposition": "attachment; filename=samplesheet.tsv"},
    )


@router.get("/demos/patients.tsv")
def demo_patients() -> Response:
    return Response(
        content=DEMO_PATIENTS,
        media_type="text/tab-separated-values",
        headers={"Content-Disposition": "attachment; filename=patients.tsv"},
    )


@router.get("", response_model=list[ProjectSummary])
def list_projects(
    principal: CurrentUserDep,
    db: DbDep,
    started_only: bool = Query(False),
) -> list[ProjectSummary]:
    stmt = select(Project).order_by(Project.created_at.desc())
    if not principal.is_admin:
        stmt = stmt.where(Project.user_id == principal.id)
    if started_only:
        stmt = stmt.where(Project.status != "created")
    rows = db.execute(stmt).scalars().all()
    return [ProjectSummary.model_validate(r) for r in rows]


@router.post("", response_model=ProjectSummary, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, principal: CurrentUserDep, db: DbDep) -> ProjectSummary:
    if principal.id == 0:
        raise HTTPException(status_code=400, detail="Admin account cannot own projects; register a researcher user")
    proj = Project(
        user_id=principal.id,
        name=payload.name.strip(),
        analysis_mode=payload.analysis_mode,
        status="created",
        directory="",
    )
    db.add(proj)
    db.commit()
    db.refresh(proj)

    folder = project_folder_path(principal.username, proj.id, proj.name)
    folder.mkdir(parents=True, exist_ok=True)
    proj.directory = str(folder)
    db.commit()
    db.refresh(proj)
    return ProjectSummary.model_validate(proj)


@router.get("/{pid}", response_model=ProjectDetail)
def get_project(pid: int, principal: CurrentUserDep, db: DbDep) -> ProjectDetail:
    proj = get_owned_project(db, principal, pid)
    owner = db.get(User, proj.user_id)
    st, msg = samplesheet_status(proj.analysis_mode, proj.directory)
    files = [ProjectFileItem(**item) for item in list_project_files(proj.directory)]
    return ProjectDetail(
        project=ProjectSummary.model_validate(proj),
        owner_username=owner.username if owner else principal.username,
        files=files,
        fastq_ids=project_fastq_ids(proj.directory),
        samplesheet=SamplesheetStatus(state=st, message=msg),
        outputs=classify_outputs(proj.directory),
    )


@router.delete("/{pid}")
def delete_project(pid: int, principal: CurrentUserDep, db: DbDep) -> dict[str, str]:
    proj = get_owned_project(db, principal, pid)
    if proj.status in BUSY_STATES:
        raise HTTPException(status_code=409, detail="Stop active analysis before deleting project")
    if proj.directory:
        shutil.rmtree(proj.directory, ignore_errors=True)
    db.delete(proj)
    db.commit()
    return {"status": "deleted"}


@router.get("/{pid}/staging-summary")
def staging_summary(pid: int, principal: CurrentUserDep, db: DbDep) -> dict[str, object]:
    proj = get_owned_project(db, principal, pid)
    fastqs = list_fastqs(proj.directory)
    pairs, singles = detect_pairs(fastqs)
    paired_entries = [
        {"sample_id": pair_sample_id(r1), "r1": os.path.basename(r1), "r2": os.path.basename(r2)}
        for r1, r2 in pairs
    ]
    single_entries = [os.path.basename(s) for s in singles]
    ss_rows = read_rows(os.path.join(proj.directory, "samplesheet.tsv"), ("tumor_id", "normal_id"))
    pt_rows = read_rows(os.path.join(proj.directory, "patients.tsv"), ("sample_id", "patient_name"))
    return {
        "fastq_pairs": paired_entries,
        "unpaired_fastqs": single_entries,
        "samplesheet_pairs": [{"tumor_id": t, "normal_id": n} for t, n in ss_rows],
        "patient_rows": [{"sample_id": s, "patient_name": p} for s, p in pt_rows],
    }
