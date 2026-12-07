"""Tests for standalone verification, retention cleanup, Range streaming, and FASTQ/CSV previews."""
from __future__ import annotations

import gzip
from pathlib import Path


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
