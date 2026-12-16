"""Tests for standalone verification, retention cleanup, Range streaming, and FASTQ/CSV previews."""
from __future__ import annotations

import gzip


def test_standalone_verify_retention_and_previews(client, tmp_path, monkeypatch):
    from app.config import settings
    from app.services.standalone import apply_retention_policy

    monkeypatch.setattr(settings, "auth_disabled", True)

    # Create project without login (auth_disabled=True)
    res = client.post("/oraraksha/api/projects", json={"name": "standalone_demo", "analysis_mode": "somatic_paired"})
    assert res.status_code == 201, res.text
    pid = res.json()["id"]

    # Create synthetic gzipped paired FASTQs on host tmp_path
    host_dir = tmp_path / "host_fastqs"
    host_dir.mkdir()
    fq_names = [
        "P1_T_L001_R1_001.fastq.gz",
        "P1_T_L001_R2_001.fastq.gz",
        "P1_N_L001_R1_001.fastq.gz",
        "P1_N_L001_R2_001.fastq.gz",
    ]
    for fn in fq_names:
        with gzip.open(host_dir / fn, "wt", encoding="utf-8") as fh:
            fh.write("@read1\nACGTACGTACGT\n+\nIIIIIIIIIIII\n@read2\nGGGGCCCCAAAA\n+\nHHHHHHHHHHHH\n")

    sheet = (
        "patient_id\tsample_name\tsample_type\tfastq_path\n"
        f"P1\tP1_T\ttumor\t{host_dir / fq_names[0]}\n"
        f"P1\tP1_T\ttumor\t{host_dir / fq_names[1]}\n"
        f"P1\tP1_N\tnormal\t{host_dir / fq_names[2]}\n"
        f"P1\tP1_N\tnormal\t{host_dir / fq_names[3]}\n"
    )
    bed = "chr17\t7661779\t7687550\tTP53\n"

    # Verify & stage inputs
    vres = client.post(
        f"/oraraksha/api/projects/{pid}/verify",
        data={"analysis_mode": "somatic_paired"},
        files={
            "samplesheet": ("sheet.tsv", sheet.encode("utf-8"), "text/tab-separated-values"),
            "bed_file": ("target.bed", bed.encode("utf-8"), "text/plain"),
        },
    )
    assert vres.status_code == 200, vres.text
    vdata = vres.json()
    assert vdata["ok"] is True
    assert vdata["counts"] == {"fastqs": 4, "samples": 2, "patients": 1}
    assert vdata["bed"]["regions"] == 1
    assert any(n["id"] == "fastqc" and n["total_items"] == 4 for n in vdata["dag"]["nodes"])

    # Workflow state returns DAG with counters
    ws = client.get(f"/oraraksha/api/projects/{pid}/workflow-state")
    assert ws.status_code == 200
    assert ws.json()["counts"]["fastqs"] == 4

    # WebSocket delivers initial snapshot immediately without holding a DB pool lock
    with client.websocket_connect(f"/oraraksha/api/projects/{pid}/ws") as ws_conn:
        snap = ws_conn.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["workflow_state"]["counts"]["fastqs"] == 4

    # FASTQ preview works through top-level symlink
    fq_prev = client.get(f"/oraraksha/api/projects/{pid}/preview/fastq", params={"path": fq_names[0], "limit": 10})
    assert fq_prev.status_code == 200, fq_prev.text
    assert len(fq_prev.json()["records"]) == 2
    assert fq_prev.json()["records"][0]["id"] == "read1"

    # HTTP Range request (206 Partial Content) on target.bed
    rng = client.get(f"/oraraksha/api/projects/{pid}/files/target.bed", headers={"Range": "bytes=0-4"})
    assert rng.status_code == 206
    assert rng.text == "chr17"
    assert rng.headers["accept-ranges"] == "bytes"

    from app.services.storage import project_folder_path

    # Create mock outputs and test table preview + retention cleanup
    proj_dir = project_folder_path("local", pid, "standalone_demo")
    (proj_dir / "trimmed").mkdir(exist_ok=True)
    (proj_dir / "trimmed" / "tmp.fastq.gz").write_bytes(b"abc")
    (proj_dir / "bams").mkdir(exist_ok=True)
    (proj_dir / "bams" / "P1_T.sorted.bam").write_bytes(b"bam")
    (proj_dir / "annovar").mkdir(exist_ok=True)
    csv_p = proj_dir / "annovar" / "P1_T_annotated.hg38_exonic_splicing_rare.csv"
    csv_p.write_text("Gene.refGene,VAF\nTP53,0.42\n", encoding="utf-8")

    tbl = client.get(
        f"/oraraksha/api/projects/{pid}/preview/table",
        params={"path": "annovar/P1_T_annotated.hg38_exonic_splicing_rare.csv", "q": "TP53"},
    )
    assert tbl.status_code == 200
    assert tbl.json()["rows"] == [{"Gene.refGene": "TP53", "VAF": "0.42"}]

    apply_retention_policy(str(proj_dir), "keep_final_and_bams")
    assert not (proj_dir / "trimmed").exists()
    assert (proj_dir / "bams" / "P1_T.sorted.bam").exists()

    apply_retention_policy(str(proj_dir), "final_only")
    assert not (proj_dir / "bams").exists()
    assert csv_p.exists()


def test_standalone_verify_rejects_missing_file(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "auth_disabled", True)
    pid = client.post("/oraraksha/api/projects", json={"name": "bad_demo", "analysis_mode": "somatic_paired"}).json()["id"]
    bad_sheet = "patient_id\tsample_name\tsample_type\tfastq_path\nP1\tP1_T\ttumor\t/nonexistent/file_R1.fastq.gz\n"
    vres = client.post(
        f"/oraraksha/api/projects/{pid}/verify",
        data={"analysis_mode": "somatic_paired"},
        files={"samplesheet": ("bad.tsv", bad_sheet.encode("utf-8"), "text/tab-separated-values")},
    )
    assert vres.status_code == 200
    assert vres.json()["ok"] is False
    assert vres.json()["rows"][0]["ok"] is False
    assert "File not found: /nonexistent/file_R1.fastq.gz" in vres.json()["errors"][0]

    win_path = r"C:\Users\alice\data\P1_T_R1.fastq.gz"
    win_sheet = f"patient_id\tsample_name\tsample_type\tfastq_path\nP1\tP1_T\ttumor\t{win_path}\n"
    wres = client.post(
        f"/oraraksha/api/projects/{pid}/verify",
        data={"analysis_mode": "somatic_paired"},
        files={"samplesheet": ("win_bad.tsv", win_sheet.encode("utf-8"), "text/tab-separated-values")},
    )
    assert wres.status_code == 200
    wdata = wres.json()
    assert wdata["ok"] is False
    assert wdata["rows"][0]["fastq_path"] == win_path
    assert wdata["errors"][0] == f"Row 2 (P1_T): File not found: {win_path}"
    assert "/mnt/c" not in wdata["errors"][0]
    assert "mounted host root" not in wdata["errors"][0]


def test_project_stats_clinician_charts(tmp_path):
    from app.services.standalone import compute_project_stats

    pdir = tmp_path / "proj"
    (pdir / "annovar").mkdir(parents=True)
    (pdir / "mapinsights" / "P1_T").mkdir(parents=True)
    (pdir / "mapinsights" / "P1_T" / "summary.txt").write_text(
        "Mean coverage: 142.5\nMean mapping quality: 58.2\n", encoding="utf-8"
    )
    (pdir / "annovar" / "P1_T_annotated.hg38_exonic_splicing_rare.csv").write_text(
        "Gene.refGene,ExonicFunc.refGene,Func.refGene,Ref,Alt,Tumor_VAF,Tumor_DP,CLNSIG\n"
        "TP53,nonsynonymous SNV,exonic,G,A,0.42,180,Pathogenic\n"
        "PIK3CA,frameshift deletion,exonic,AT,A,0.18,120,Uncertain_significance\n",
        encoding="utf-8",
    )
    (pdir / "annovar" / "P1_T_germline_annotated.hg38_exonic_splicing_rare.csv").write_text(
        "Gene.refGene,ExonicFunc.refGene,Func.refGene,Ref,Alt,VAF,DP,CLNSIG\n"
        "BRCA2,stopgain,exonic,C,T,0.51,95,Likely_pathogenic\n",
        encoding="utf-8",
    )

    stats = compute_project_stats(str(pdir), {"nodes": []})
    assert stats["coverage"]["mean_coverage"] == 142.5
    assert stats["coverage"]["mean_mq"] == 58.2
    assert len(stats["variants"]["vaf_depth"]) == 3
    assert stats["variants"]["clinsig"]["pathogenic_total"] == 2
    assert stats["variants"]["clinsig"]["somatic"][0] == 1
    assert stats["variants"]["clinsig"]["germline"][1] == 1
    assert set(stats["variants"]["oncoprint"]["genes"]) == {"TP53", "PIK3CA", "BRCA2"}
    assert len(stats["variants"]["oncoprint"]["cells"]) == 3


def test_workflow_state_error_and_resume_chain(tmp_path):
    from datetime import datetime
    from types import SimpleNamespace

    from app.services.standalone import build_workflow_dag, compute_workflow_state

    pdir = tmp_path / "proj"
    pdir.mkdir()
    dag = build_workflow_dag("germline", 2, 1, 1)
    (pdir / "standalone_manifest.json").write_text(
        __import__("json").dumps({"dag": dag, "counts": {"fastqs": 2, "samples": 1, "patients": 1}}),
        encoding="utf-8",
    )

    t0 = datetime(2026, 12, 16, 10, 0, 0)  # naive UTC (as returned by SQLite)
    events_run1 = [
        SimpleNamespace(job_run_id=1, rule_name="fastqc_raw", stage="fastqc", sample_id="S1_R1", state="completed", created_at=t0),
        SimpleNamespace(job_run_id=1, rule_name="fastqc_raw", stage="fastqc", sample_id="S1_R2", state="completed", created_at=t0),
        SimpleNamespace(job_run_id=1, rule_name="trimmomatic", stage="trimming", sample_id="S1", state="completed", created_at=t0),
        SimpleNamespace(job_run_id=1, rule_name="bwa_mem", stage="alignment", sample_id="S1", state="running", created_at=t0),
    ]

    # On pipeline error, completed nodes stay completed; running/unreached nodes become failed with no spinner.
    err_state = compute_workflow_state(
        str(pdir), "germline", "error", "keep_final_and_bams", events_run1, active_run_id=1, run_started_at=t0
    )
    assert err_state["started_at"].endswith("+00:00")
    by_id = {n["id"]: n for n in err_state["nodes"]}
    assert by_id["fastqc"]["status"] == "completed"
    assert by_id["trimming"]["status"] == "completed"
    assert by_id["alignment"]["status"] == "failed"
    assert by_id["alignment"]["processing_count"] == 0
    assert by_id["report"]["status"] == "failed"

    # Stopped runs also mark non-completed nodes failed (no stuck spinner).
    stop_state = compute_workflow_state(
        str(pdir), "germline", "stopped", "keep_final_and_bams", events_run1, active_run_id=1, run_started_at=t0
    )
    by_id_stop = {n["id"]: n for n in stop_state["nodes"]}
    assert by_id_stop["fastqc"]["status"] == "completed"
    assert by_id_stop["alignment"]["status"] == "failed"
    assert by_id_stop["alignment"]["processing_count"] == 0
    assert by_id_stop["report"]["status"] == "failed"

    # On resume (active_run_id=2), completed items from run 1 stay completed; run 1 running/error items reset to queued
    # until run 2 picks them up.
    events_run2 = events_run1 + [
        SimpleNamespace(job_run_id=2, rule_name="bwa_mem", stage="alignment", sample_id="S1", state="running", created_at=t0),
    ]
    res_state = compute_workflow_state(
        str(pdir), "germline", "running", "keep_final_and_bams", events_run2, active_run_id=2, run_started_at=t0
    )
    by_id_res = {n["id"]: n for n in res_state["nodes"]}
    assert by_id_res["fastqc"]["status"] == "completed"
    assert by_id_res["trimming"]["status"] == "completed"
    assert by_id_res["alignment"]["status"] == "running"
    assert by_id_res["report"]["status"] == "queued"
