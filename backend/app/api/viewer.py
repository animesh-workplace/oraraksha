"""42basepairs-style in-browser file previews (FASTQ, BAM, VCF/CSV) and HTTP Range streaming for Gosling.js."""
from __future__ import annotations

import csv
import gzip
import mimetypes
import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse

from app.api.projects import get_owned_project
from app.auth.deps import CurrentUserDep, DbDep
from app.config import settings
from app.services.storage import safe_project_file

router = APIRouter(tags=["viewer"])

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_REGION_RE = re.compile(r"^[A-Za-z0-9._-]+(?::\d+(?:-\d+)?)?$")


def _file_chunk_iterator(path: Path, start: int, length: int, chunk_size: int = 256 * 1024) -> Iterator[bytes]:
    with open(path, "rb") as fh:
        fh.seek(start)
        remaining = length
        while remaining > 0:
            data = fh.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


def _serve_ranged_file(target: Path, request: Request, download: int = 0) -> Response:
    file_size = target.stat().st_size
    low = target.name.lower()
    if low.endswith(".pdf"):
        media_type = "application/pdf"
    elif low.endswith(".html"):
        media_type = "text/html; charset=utf-8"
    elif low.endswith((".bam", ".bai", ".gz", ".tbi", ".fa", ".fai")):
        media_type = "application/octet-stream"
    else:
        media_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"

    disposition = "attachment" if download else "inline"
    base_headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'{disposition}; filename="{target.name}"',
        "Access-Control-Expose-Headers": "Content-Range, Content-Length, Accept-Ranges",
    }

    range_header = request.headers.get("range", "").strip()
    if range_header:
        m = _RANGE_RE.match(range_header)
        if not m:
            raise HTTPException(status_code=416, detail="Invalid Range header")
        s_raw, e_raw = m.groups()
        if s_raw == "" and e_raw == "":
            raise HTTPException(status_code=416, detail="Empty Range header")
        if s_raw == "":
            suffix = int(e_raw)
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(s_raw)
            end = int(e_raw) if e_raw != "" else file_size - 1
        if start >= file_size or end < start:
            raise HTTPException(
                status_code=416,
                detail="Range Not Satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        end = min(end, file_size - 1)
        length = end - start + 1
        headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(length),
        }
        if request.method == "HEAD":
            return Response(status_code=206, headers=headers, media_type=media_type)
        return StreamingResponse(
            _file_chunk_iterator(target, start, length),
            status_code=206,
            headers=headers,
            media_type=media_type,
        )

    headers = {**base_headers, "Content-Length": str(file_size)}
    if request.method == "HEAD":
        return Response(status_code=200, headers=headers, media_type=media_type)
    return StreamingResponse(
        _file_chunk_iterator(target, 0, file_size),
        status_code=200,
        headers=headers,
        media_type=media_type,
    )


@router.api_route("/reference/hg38/{filename}", methods=["GET", "HEAD"])
def stream_reference_file(filename: str, request: Request, principal: CurrentUserDep) -> Response:
    if filename not in ("GRCh38.p14.genome.fa", "GRCh38.p14.genome.fa.fai"):
        raise HTTPException(status_code=404, detail="Reference file not allowed")
    target = Path(settings.resources_dir) / "hg38" / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Reference file not found")
    return _serve_ranged_file(target, request, download=0)


@router.api_route("/projects/{pid}/files/{relpath:path}", methods=["GET", "HEAD"])
def stream_project_file(
    pid: int,
    relpath: str,
    request: Request,
    principal: CurrentUserDep,
    db: DbDep,
    download: int = Query(0),
) -> Response:
    proj = get_owned_project(db, principal, pid)
    target = safe_project_file(proj.directory, relpath)
    if target is None:
        raise HTTPException(status_code=404, detail="File not found")
    return _serve_ranged_file(target, request, download=download)


@router.get("/projects/{pid}/preview/fastq")
def preview_fastq(
    pid: int,
    principal: CurrentUserDep,
    db: DbDep,
    path: str = Query(...),
    offset: int = Query(0, ge=0, le=100000),
    limit: int = Query(40, ge=1, le=200),
    q: str = Query(""),
) -> dict:
    proj = get_owned_project(db, principal, pid)
    target = safe_project_file(proj.directory, path)
    if target is None:
        raise HTTPException(status_code=404, detail="FASTQ file not found")

    needle = q.strip().lower()
    opener = gzip.open if target.name.lower().endswith(".gz") else open
    records: list[dict[str, object]] = []
    matched = 0
    has_more = False

    with opener(target, "rt", encoding="utf-8", errors="replace") as fh:
        while True:
            h = fh.readline()
            if not h:
                break
            seq = fh.readline().strip()
            _plus = fh.readline()
            qual = fh.readline().strip()
            rid = h.strip().lstrip("@")
            if needle and needle not in rid.lower() and needle not in seq.lower():
                continue
            if matched < offset:
                matched += 1
                continue
            if len(records) >= limit:
                has_more = True
                break
            length = len(seq)
            gc = sum(1 for ch in seq.upper() if ch in ("G", "C"))
            avg_q = round(sum(ord(c) - 33 for c in qual) / max(len(qual), 1), 1)
            records.append(
                {
                    "id": rid,
                    "seq": seq,
                    "qual": qual,
                    "length": length,
                    "gc_pct": round((gc / max(length, 1)) * 100.0, 1),
                    "avg_q": avg_q,
                }
            )
            matched += 1

    return {
        "path": path,
        "filename": target.name,
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "records": records,
    }


@router.get("/projects/{pid}/preview/bam")
def preview_bam(
    pid: int,
    principal: CurrentUserDep,
    db: DbDep,
    path: str = Query(...),
    region: str = Query(""),
    offset: int = Query(0, ge=0, le=50000),
    limit: int = Query(80, ge=1, le=250),
    q: str = Query(""),
) -> dict:
    proj = get_owned_project(db, principal, pid)
    target = safe_project_file(proj.directory, path)
    if target is None or not target.name.lower().endswith(".bam"):
        raise HTTPException(status_code=404, detail="BAM file not found")

    samtools = shutil.which("samtools")
    if not samtools:
        raise HTTPException(status_code=503, detail="samtools is not available in this runtime")

    reg = region.strip()
    if reg and not _REGION_RE.match(reg):
        raise HTTPException(status_code=400, detail="Invalid genomic region (use e.g. chr17 or chr17:7661779-7687550)")

    contigs: list[dict[str, object]] = []
    bai_exists = Path(str(target) + ".bai").is_file()
    if bai_exists:
        idx_res = subprocess.run([samtools, "idxstats", str(target)], capture_output=True, text=True, timeout=15, check=False)
        if idx_res.returncode == 0:
            for line in idx_res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 3 and parts[0] != "*" and int(parts[2]) > 0:
                    contigs.append({"name": parts[0], "length": int(parts[1]), "mapped": int(parts[2])})

    cmd = [samtools, "view", str(target)]
    if reg:
        cmd.append(reg)

    needle = q.strip().lower()
    reads: list[dict[str, object]] = []
    matched = 0
    has_more = False
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if needle and needle not in line.lower():
                continue
            if matched < offset:
                matched += 1
                continue
            if len(reads) >= limit:
                has_more = True
                break
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 11:
                continue
            reads.append(
                {
                    "qname": cols[0],
                    "flag": int(cols[1]),
                    "rname": cols[2],
                    "pos": int(cols[3]),
                    "mapq": int(cols[4]),
                    "cigar": cols[5],
                    "rnext": cols[6],
                    "pnext": int(cols[7]),
                    "tlen": int(cols[8]),
                    "seq": cols[9],
                    "qual": cols[10],
                }
            )
            matched += 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()

    return {
        "path": path,
        "filename": target.name,
        "bai_available": bai_exists,
        "region": reg,
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "contigs": contigs[:60],
        "reads": reads,
    }


@router.get("/projects/{pid}/preview/table")
def preview_table(
    pid: int,
    principal: CurrentUserDep,
    db: DbDep,
    path: str = Query(...),
    offset: int = Query(0, ge=0, le=100000),
    limit: int = Query(100, ge=1, le=500),
    q: str = Query(""),
) -> dict:
    proj = get_owned_project(db, principal, pid)
    target = safe_project_file(proj.directory, path)
    if target is None:
        raise HTTPException(status_code=404, detail="Table file not found")

    low = target.name.lower()
    needle = q.strip().lower()
    opener = gzip.open if low.endswith(".gz") else open
    columns: list[str] = []
    rows: list[dict[str, str]] = []
    matched = 0
    has_more = False

    with opener(target, "rt", encoding="utf-8", errors="replace") as fh:
        if low.endswith((".vcf", ".vcf.gz")):
            for line in fh:
                if line.startswith("##"):
                    continue
                if line.startswith("#CHROM"):
                    columns = line.lstrip("#").rstrip("\n").split("\t")
                    continue
                if not columns:
                    continue
                if needle and needle not in line.lower():
                    continue
                if matched < offset:
                    matched += 1
                    continue
                if len(rows) >= limit:
                    has_more = True
                    break
                vals = line.rstrip("\n").split("\t")
                rows.append({col: vals[i] if i < len(vals) else "" for i, col in enumerate(columns)})
                matched += 1
        else:
            first = fh.readline()
            if first:
                delim = "\t" if ("\t" in first and not low.endswith(".csv")) else ","
                fh.seek(0)
                reader = csv.DictReader(fh, delimiter=delim)
                columns = list(reader.fieldnames or [])
                for row in reader:
                    if needle and not any(needle in (v or "").lower() for v in row.values()):
                        continue
                    if matched < offset:
                        matched += 1
                        continue
                    if len(rows) >= limit:
                        has_more = True
                        break
                    rows.append({c: (row.get(c) or "") for c in columns})
                    matched += 1

    return {
        "path": path,
        "filename": target.name,
        "columns": columns,
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "rows": rows,
    }
