"""Unit tests for workflow/scripts modules."""
from __future__ import annotations

import csv
import gzip
import os
import sys
from pathlib import Path

from oraraksha_workflow_core.filter_variants import filter_annotated_csv
from oraraksha_workflow_core.mane_lookup import load_mane, pick_transcript, transcripts_for, variant_type_words
from oraraksha_workflow_core.progress_hook import RULE_TO_STAGE, emit_event, stage_for_rule, stage_pct
from oraraksha_workflow_core.report_pdf import generate_report_from_files
from oraraksha_workflow_core.samplesheet import (
    check_pairs_against_fastq,
    detect_pairs,
    fastq_sample_ids,
    parse_patients,
    parse_samplesheet,
)
from oraraksha_workflow_core.vcf_to_csv import ad_parts, vaf_from


def test_progress_hook_rule_stage_mapping(capsys) -> None:
    assert stage_for_rule("patient_pdf") == "report"
    assert RULE_TO_STAGE["mutect2_paired"] == "calling"
    assert RULE_TO_STAGE["germline_calling_parallel"] == "germline_calling"
    assert RULE_TO_STAGE["annovar_annotate_germline"] == "germline_annotation"
    assert RULE_TO_STAGE["filter_and_csv_germline"] == "germline_annotation"
    assert stage_pct("fastqc") > 0
    emit_event("annotation", "S1", "patient_pdf", "completed")
    err = capsys.readouterr().err
    assert "ORARAKSHA_EVENT" in err
    assert '"stage": "report"' in err


def test_samplesheet_and_pairing(tmp_path: Path) -> None:
    files = []
    for name in ("P1_T_R1.fastq.gz", "P1_T_R2.fastq.gz", "P1_N_R1.fastq.gz", "P1_N_R2.fastq.gz"):
        p = tmp_path / name
        p.write_text("", encoding="utf-8")
        files.append(str(p))

    pairs, singles = detect_pairs(files)
    assert len(pairs) == 2
    assert singles == []
    assert fastq_sample_ids(str(tmp_path)) == ["P1_N", "P1_T"]

    rows, err = parse_samplesheet("tumor_id\tnormal_id\nP1_T\tP1_N\n")
    assert err is None
    assert rows == [("P1_T", "P1_N")]
    assert check_pairs_against_fastq(rows, fastq_sample_ids(str(tmp_path))) is None

    _, bad_err = parse_samplesheet("tumor_id\tnormal_id\nP1_T\tP1_T\n")
    assert bad_err is not None

    prows, perr = parse_patients("sample_id,patient_name\nP1_T,Patient One\n")
    assert perr is None
    assert prows == [("P1_T", "Patient One")]


def test_ad_vaf_and_filtering(tmp_path: Path) -> None:
    assert ad_parts("40,10") == (40, 10)
    assert vaf_from(40, 10) == "0.2000"

    in_csv = tmp_path / "ann.csv"
    sub_csv = tmp_path / "sub.csv"
    fin_csv = tmp_path / "fin.csv"
    fields = [
        "SampleID", "Chr", "Start", "End", "Ref", "Alt", "FILTER",
        "Func.refGene", "ExonicFunc.refGene", "AAChange.refGene", "Gene.refGene", "GeneDetail.refGene",
        "CLNSIG", "1000g2015aug_all", "1000g2015aug_afr", "1000g2015aug_amr",
        "1000g2015aug_eas", "1000g2015aug_eur", "1000g2015aug_sas",
        "AF", "AF_popmax", "non_cancer_AF_popmax",
        "Tumor_GT", "Tumor_DP", "Tumor_AD_Ref", "Tumor_AD_Alt", "Tumor_VAF", "Tumor_SB",
        "Normal_GT", "Normal_DP", "Normal_AD_Ref", "Normal_AD_Alt", "Normal_VAF", "Normal_SB",
        "FS", "SOR",
    ]
    rows = [
        {
            "SampleID": "P1_T", "Chr": "chr17", "Start": "7674220", "End": "7674220", "Ref": "C", "Alt": "T",
            "FILTER": "PASS", "Func.refGene": "exonic", "ExonicFunc.refGene": "nonsynonymous SNV",
            "AAChange.refGene": "TP53:NM_000546.6:exon7:c.G743A:p.R248Q", "Gene.refGene": "TP53",
            "GeneDetail.refGene": ".", "CLNSIG": "Pathogenic",
            "1000g2015aug_all": "0.0001", "Tumor_VAF": "0.4200", "Tumor_DP": "120",
            "Normal_VAF": "0.0000", "Normal_DP": "80",
        },
        {
            "SampleID": "P1_T", "Chr": "chr1", "Start": "100", "End": "100", "Ref": "A", "Alt": "G",
            "FILTER": "PASS", "Func.refGene": "intronic", "ExonicFunc.refGene": ".",
            "AAChange.refGene": ".", "Gene.refGene": "GENE1", "1000g2015aug_all": "0.0001",
            "Tumor_VAF": "0.5000", "Tumor_DP": "90",
        },
        {
            "SampleID": "P1_T", "Chr": "chr2", "Start": "200", "End": "200", "Ref": "G", "Alt": "A",
            "FILTER": "PASS", "Func.refGene": "exonic", "ExonicFunc.refGene": "nonsynonymous SNV",
            "AAChange.refGene": "PIK3CA:NM_006218.4:exon10:c.G1633A:p.E545K", "Gene.refGene": "PIK3CA",
            "1000g2015aug_all": "0.05", "Tumor_VAF": "0.3000", "Tumor_DP": "90",
        },
    ]
    with open(in_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})

    kept = filter_annotated_csv(str(in_csv), str(sub_csv), str(fin_csv), paired=True)
    assert kept == 1
    with open(fin_csv, newline="", encoding="utf-8") as fh:
        out_rows = list(csv.DictReader(fh))
    assert out_rows[0]["Gene.refGene"] == "TP53"


def test_mane_and_pdf_generation(tmp_path: Path) -> None:
    mane_gz = tmp_path / "MANE.GRCh38.v1.3.summary.txt.gz"
    with gzip.open(mane_gz, "wt", encoding="utf-8") as fh:
        fh.write("#NCBI_GeneID\tEnsembl_Gene\tHGNC_ID\tsymbol\tname\tRefSeq_nuc\tRefSeq_prot\tEnsembl_nuc\tEnsembl_prot\tMANE_status\n")
        fh.write("7157\tENSG1\tHGNC:11998\tTP53\tTP53\tNM_000546.6\tNP_000537.3\tENST1\tENSP1\tMANE Select\n")
        fh.write("675\tENSG2\tHGNC:1101\tBRCA2\tBRCA2\tNM_000059.4\tNP_000050.3\tENST2\tENSP2\tMANE Select\n")

    mane = load_mane(str(mane_gz))
    assert mane is not None and mane["NM_000546"] == "MANE Select"

    trs = transcripts_for({"AAChange.refGene": "TP53:NM_000546.6:exon7:c.G743A:p.R248Q", "Gene.refGene": "TP53"})
    best, nm, label, _ = pick_transcript(trs, "TP53", mane)
    assert best is not None and nm == "NM_000546.6" and label == "MANE Select"
    assert variant_type_words({"Func.refGene": "exonic", "ExonicFunc.refGene": "nonsynonymous SNV"}).startswith("Missense")

    fin_csv = tmp_path / "final.csv"
    with open(fin_csv, "w", newline="", encoding="utf-8") as fh:
        fields = [
            "SampleID", "Chr", "Start", "End", "Ref", "Alt", "FILTER",
            "Func.refGene", "ExonicFunc.refGene", "AAChange.refGene", "Gene.refGene", "GeneDetail.refGene",
            "VAF", "DP",
        ]
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerow({
            "SampleID": "S1", "Chr": "chr13", "Start": "32340300", "End": "32340300", "Ref": "A", "Alt": "G",
            "FILTER": "PASS", "Func.refGene": "exonic", "ExonicFunc.refGene": "stopgain",
            "AAChange.refGene": "BRCA2:NM_000059.4:exon11:c.A5946G:p.S1982*", "Gene.refGene": "BRCA2",
            "GeneDetail.refGene": ".", "VAF": "0.4900", "DP": "95",
        })

    patients_tsv = tmp_path / "patients.tsv"
    patients_tsv.write_text("sample_id\tpatient_name\nS1\tTest Patient\n", encoding="utf-8")

    pdf_out = tmp_path / "S1_report.pdf"
    ok = generate_report_from_files(
        final_csv=str(fin_csv),
        pdf_out=str(pdf_out),
        prefix="S1",
        query_sample="S1",
        analysis_mode="germline",
        project_name="Germline Verification",
        tumor_bam="",
        patients_tsv=str(patients_tsv),
        mane_file=str(mane_gz),
    )
    assert ok is True
    assert pdf_out.exists() and pdf_out.read_bytes().startswith(b"%PDF")

    # Unified Somatic + Germline PDF
    unified_pdf = tmp_path / "S1_unified_report.pdf"
    ok2 = generate_report_from_files(
        final_csv=str(fin_csv),
        germline_csv=str(fin_csv),
        pdf_out=str(unified_pdf),
        prefix="S1",
        query_sample="S1",
        analysis_mode="somatic_tumoronly",
        project_name="Somatic+Germline Verification",
        tumor_bam="",
        patients_tsv=str(patients_tsv),
        mane_file=str(mane_gz),
    )
    assert ok2 is True
    assert unified_pdf.exists() and unified_pdf.read_bytes().startswith(b"%PDF")


def test_filter_drops_synonymous_for_germline(tmp_path: Path) -> None:
    in_csv = tmp_path / "in.csv"
    sub_csv = tmp_path / "sub.csv"
    fin_csv = tmp_path / "fin.csv"
    fields = ["Gene.refGene", "Func.refGene", "ExonicFunc.refGene", "1000g2015aug_all", "VAF"]
    with open(in_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerow({"Gene.refGene": "BRCA2", "Func.refGene": "exonic", "ExonicFunc.refGene": "synonymous SNV", "1000g2015aug_all": ".", "VAF": "0.50"})
        w.writerow({"Gene.refGene": "TP53", "Func.refGene": "exonic", "ExonicFunc.refGene": "nonsynonymous SNV", "1000g2015aug_all": ".", "VAF": "0.45"})
    kept = filter_annotated_csv(str(in_csv), str(sub_csv), str(fin_csv), paired=False, drop_synonymous=True)
    assert kept == 1
    with open(fin_csv, newline="", encoding="utf-8") as fh:
        out_rows = list(csv.DictReader(fh))
    assert out_rows[0]["Gene.refGene"] == "TP53"
