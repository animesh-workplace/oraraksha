"""Clinical PDF report builder and MapInsights/samtools QC metric extractor."""
from __future__ import annotations

import argparse
import base64
import csv
import os
import re
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from .mane_lookup import load_mane, pick_transcript, row_genes, transcripts_for, variant_type_words
from .samplesheet import read_rows

SOMATIC_PANEL: dict[str, tuple[str, str, str]] = {
    "TP53": ("Tumour Suppressor", "G1/S Checkpoint & Apoptosis", "Loss of genome stability & apoptosis execution"),
    "CASP8": ("Tumour Suppressor", "Extrinsic Apoptotic Cascade", "Evades death receptor-mediated cell death"),
    "FAT1": ("Tumour Suppressor", "Wnt/beta-catenin & Hippo pathways", "Enhances EMT, invasion, and stemness"),
    "PIK3CA": ("Oncogene", "PI3K / AKT / mTOR Signaling", "Drives cell survival, growth, and metabolism"),
    "NOTCH1": ("Tumour Suppressor", "Squamous Epithelial Differentiation", "Blocks differentiation, retains stemness"),
    "HRAS": ("Oncogene", "RAS / MAPK / ERK Signaling", "Sustained mitogenic growth (tobacco-linked)"),
    "KMT2B": ("Epigenetic Suppressor", "H3K4 Histone Methylation", "Chromatin silencing of lineage markers"),
    "ARID2": ("Epigenetic Suppressor", "SWI/SNF Chromatin Remodeling", "Nucleosome remodeling & transcriptional dysregulation"),
    "EP300": ("Epigenetic Suppressor", "Histone Acetyltransferase (HAT) activity", "Loss of p53 coactivation & transcriptional control"),
    "FBXW7": ("Tumour Suppressor", "Ubiquitin-Proteasome System", "Accumulation of oncogenes (c-Myc, Cyclin E)"),
    "BRCA2": ("Tumour Suppressor", "Homologous Recombination DNA Repair", "Loss of DSB repair, increases genomic instability"),
    "TGFBR2": ("Tumour Suppressor", "Canonical Smad Cytostatic Axis", "Loss of growth arrest & immune evasion"),
    "CDKN2A": ("Tumour Suppressor", "CDK4/6-Rb Cell Cycle Axis", "Unrestricted G1 to S phase transition"),
}
GERMLINE_PANEL: dict[str, tuple[str, str, str]] = {
    "BRCA2": SOMATIC_PANEL["BRCA2"],
}
IGNORE_SYNONYMOUS_FOR_DRIVER = True

_COV_LABEL = re.compile(r"(mean\s*(?:coverage|depth)[^0-9\-]{0,40})([0-9]+(?:\.[0-9]+)?)", re.I)
_MQ_LABEL = re.compile(r"(mean\s*(?:mapping\s*quality|mapq)[^0-9\-]{0,40})([0-9]+(?:\.[0-9]+)?)", re.I)


def embed_pngs_in_html(html_path: str) -> None:
    try:
        with open(html_path, encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
    except OSError:
        return
    base = os.path.dirname(html_path)

    def repl(m: re.Match[str]) -> str:
        quote, rel = m.group(2), m.group(3)
        if rel.startswith(("data:", "http:", "https:")):
            return m.group(0)
        p = os.path.normpath(os.path.join(base, rel))
        if os.path.exists(p):
            with open(p, "rb") as img:
                b64 = base64.b64encode(img.read()).decode()
            return f"{m.group(1)}src={quote}data:image/png;base64,{b64}{quote}"
        return m.group(0)

    new = re.sub(r"(\s)src=(['\"])([^'\"]+\.png)\2", repl, txt)
    if new != txt:
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(new)


def _parse_mapinsights(mi_dir: str) -> tuple[float | None, float | None]:
    cov = mq = None
    if not mi_dir or not os.path.isdir(mi_dir):
        return None, None
    for root, _, files in os.walk(mi_dir):
        for fn in sorted(files):
            if not fn.lower().endswith((".json", ".tsv", ".csv", ".txt", ".html")):
                continue
            try:
                with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
            except OSError:
                continue
            if fn.lower().endswith(".html"):
                txt = re.sub(r"<[^>]+>", " ", txt)
                txt = re.sub(r"data:image/[^\"' ]+", " ", txt)
            txt = txt.replace('"', " ").replace("\t", " ").replace(",", " ").replace(":", " ")
            if cov is None:
                m = _COV_LABEL.search(txt)
                if m:
                    cov = float(m.group(2))
            if mq is None:
                m = _MQ_LABEL.search(txt)
                if m:
                    mq = float(m.group(2))
            if cov is not None and mq is not None:
                return cov, mq
    return cov, mq


def _sh_float(cmd: str) -> float | None:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, executable="/bin/bash", check=False)
        return float(r.stdout.strip())
    except (ValueError, OSError):
        return None


def sample_qc_metrics(
    bam: str, bed: str | None, mi_dir: str, samtools_bin: str = "samtools"
) -> tuple[float | None, float | None]:
    cov, mq = _parse_mapinsights(mi_dir)
    if (cov is None or mq is None) and bam and os.path.exists(bam):
        q_sam = shlex.quote(samtools_bin)
        q_bam = shlex.quote(bam)
        if bed and os.path.exists(bed):
            q_bed = shlex.quote(bed)
            c2 = _sh_float(f"{q_sam} depth -a -b {q_bed} {q_bam} | awk '{{s+=$3;n++}} END{{if(n)print s/n}}'")
            m2 = _sh_float(f"{q_sam} view -F 2308 -L {q_bed} {q_bam} | awk '{{s+=$5;n++}} END{{if(n)print s/n}}'")
        else:
            c2 = _sh_float(f"{q_sam} coverage {q_bam} | awk 'NR>1{{l=$3-$2+1;s+=$7*l;n+=l}} END{{if(n)print s/n}}'")
            m2 = _sh_float(f"{q_sam} coverage {q_bam} | awk 'NR>1{{s+=$9*$4;n+=$4}} END{{if(n)print s/n}}'")
        cov = cov if cov is not None else c2
        mq = mq if mq is not None else m2
    return cov, mq


def lookup_patient(patients: dict[str, str], bam_id: str) -> tuple[str | None, str | None]:
    if bam_id in patients:
        return bam_id, patients[bam_id]
    best: str | None = None
    for sid in patients:
        if bam_id.startswith(sid + "_") and (best is None or len(sid) > len(best)):
            best = sid
    if best:
        return best, patients[best]
    return None, None


def _make_logo_flowable(filename: str, max_w: float, max_h: float) -> Any | None:
    """Return an aspect-ratio-preserving ReportLab Image from package assets if present."""
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image

    asset = Path(__file__).resolve().parent / "assets" / filename
    if not asset.is_file():
        return None
    try:
        iw, ih = ImageReader(str(asset)).getSize()
        if iw <= 0 or ih <= 0:
            return None
        scale = min(max_w / float(iw), max_h / float(ih))
        return Image(str(asset), width=iw * scale, height=ih * scale)
    except Exception:
        return None


def build_patient_pdf(pdf_path: str, ctx: dict[str, Any]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    navy = colors.HexColor("#0b3c5d")
    red = colors.HexColor("#b3261e")
    green = colors.HexColor("#1b7f3b")
    lightred = colors.HexColor("#fde8e7")
    grey = colors.HexColor("#d9e0e6")
    panel = ctx["panel"]

    footer_text = (
        f"OraRaksha | Sample {ctx['sample_id']} | Automatically generated; to be reviewed by a qualified professional."
    )

    class NumberedCanvas(canvas.Canvas):
        def __init__(self, *a: Any, **k: Any) -> None:
            canvas.Canvas.__init__(self, *a, **k)
            self._saved: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total = len(self._saved)
            for st in self._saved:
                self.__dict__.update(st)
                self.setFont("Helvetica", 7)
                self.setFillColor(colors.HexColor("#555555"))
                self.drawString(15 * mm, 9 * mm, footer_text)
                self.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Page {self._pageNumber} of {total}")
                canvas.Canvas.showPage(self)
            canvas.Canvas.save(self)

    ss = getSampleStyleSheet()
    H = ParagraphStyle("H", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=22, textColor=navy, alignment=0, spaceAfter=0)
    SUB = ParagraphStyle("SUB", parent=ss["Normal"], fontName="Helvetica", fontSize=10, textColor=colors.HexColor("#444444"))
    H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=navy, spaceBefore=10, spaceAfter=4)
    N = ParagraphStyle("N", parent=ss["Normal"], fontName="Helvetica", fontSize=9, leading=12)
    S = ParagraphStyle("S", parent=N, fontSize=7.5, leading=9.5)
    SB = ParagraphStyle("SB", parent=S, fontName="Helvetica-Bold", textColor=colors.white)
    NB = ParagraphStyle("NB", parent=N, fontName="Helvetica-Bold")

    def esc(x: Any) -> str:
        return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    ora_logo = _make_logo_flowable("logo.png", 14 * mm, 14 * mm)
    nibmg_logo = _make_logo_flowable("logo-nibmg.png", 26 * mm, 12 * mm)
    premas_logo = _make_logo_flowable("logo-premas.png", 26 * mm, 12 * mm)

    title_stack = [Paragraph("OraRaksha", H), Paragraph("Targeted sequencing - patient variant report", SUB)]
    left_cells: list[Any] = []
    left_widths: list[float] = []
    if ora_logo is not None:
        left_cells.append(ora_logo)
        left_widths.append(16 * mm)
    left_cells.append(title_stack)
    left_widths.append(104 * mm if ora_logo is not None else 120 * mm)

    partner_cells: list[Any] = []
    partner_widths: list[float] = []
    if nibmg_logo is not None:
        partner_cells.append(nibmg_logo)
        partner_widths.append(28 * mm)
    if premas_logo is not None:
        partner_cells.append(premas_logo)
        partner_widths.append(28 * mm)

    if partner_cells:
        partner_tbl = Table([partner_cells], colWidths=partner_widths)
        partner_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        hdr_tbl = Table([left_cells + [partner_tbl]], colWidths=left_widths + [sum(partner_widths) + 4 * mm])
    else:
        hdr_tbl = Table([left_cells], colWidths=left_widths)
    hdr_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))

    story: list[Any] = [hdr_tbl, Spacer(1, 6)]

    positive = bool(ctx["driver_hits"] or ctx.get("germline_driver_hits"))
    res_para = Paragraph(
        f'<font color="{"#b3261e" if positive else "#1b7f3b"}"><b>{"POSITIVE" if positive else "NEGATIVE"}</b></font>',
        N,
    )
    info: list[list[Any]] = [["Patient name", esc(ctx["patient_name"])], ["Sample ID", esc(ctx["sample_id"])]]
    if ctx["paired"]:
        info.append(["Matched normal", esc(ctx["normal_label"])])
    info.append(["Project / analysis", esc(f"{ctx['project_name']} / {ctx['analysis_label']}")])
    info.append(["Report date", datetime.now().strftime("%Y-%m-%d")])
    info.append(["Result", res_para])
    t = Table([[Paragraph(f"<b>{a}</b>", N), b if not isinstance(b, str) else Paragraph(b, N)] for a, b in info], colWidths=[45 * mm, 135 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, grey), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef3f7")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(t)

    story.append(Paragraph("Sequencing quality", H2))

    def fmt(v: float | None, suffix: str = "") -> str:
        return "n/a" if v is None else f"{v:.1f}{suffix}"

    if ctx["paired"]:
        qrows = [
            [Paragraph("<b>Sample</b>", N), Paragraph("<b>Role</b>", N), Paragraph("<b>Mean coverage</b>", N), Paragraph("<b>Mean mapping quality</b>", N)],
            [Paragraph(esc(ctx["sample_id"]), N), "Tumor", fmt(ctx["t_cov"], "x"), fmt(ctx["t_mq"])],
            [Paragraph(esc(ctx["normal_label"]), N), "Normal", fmt(ctx["n_cov"], "x"), fmt(ctx["n_mq"])],
        ]
        qt = Table(qrows, colWidths=[55 * mm, 30 * mm, 45 * mm, 50 * mm])
    else:
        qrows = [[Paragraph("<b>Mean coverage</b>", N), Paragraph("<b>Mean mapping quality</b>", N)], [fmt(ctx["t_cov"], "x"), fmt(ctx["t_mq"])]]
        qt = Table(qrows, colWidths=[90 * mm, 90 * mm])
    qt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef3f7"))]))
    story.extend([qt, Spacer(1, 3), Paragraph("Coverage is the average number of times each targeted base was read; mapping quality (higher is better) shows how confidently reads were placed on the genome.", S)])

    story.append(Paragraph("Driver gene findings", H2))
    if ctx["driver_hits"]:
        rows = [[Paragraph(h, SB) for h in ("Gene", "Variant found", "Primary class", "Key biological pathway", "Functional impact")]]
        for gene, vars_ in ctx["driver_hits"].items():
            cls, path, imp = panel[gene]
            vtxt = "<br/>".join(esc(f"#{n}: {c or '-'} / {p or '-'}") for n, c, p in vars_)
            rows.append([Paragraph(f"<b>{esc(gene)}</b>", S), Paragraph(vtxt, S), Paragraph(esc(cls), S), Paragraph(esc(path), S), Paragraph(esc(imp), S)])
        dt = LongTable(rows, colWidths=[18 * mm, 45 * mm, 28 * mm, 42 * mm, 47 * mm], repeatRows=1)
        dt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), red), ("GRID", (0, 0), (-1, -1), 0.4, grey), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, lightred])]))
        story.append(dt)
    else:
        story.append(Paragraph("No variant was detected in the driver genes assessed.", N))

    var = ctx["variants"]
    story.append(Paragraph(f"Variants reported ({len(var)})", H2))
    story.append(Paragraph("Rare exonic and splice-site variants that passed the quality filters, ordered by allele fraction. Driver genes are highlighted.", S))
    story.append(Spacer(1, 4))
    if var:
        hdr = [Paragraph(h, SB) for h in ("#", "Gene", "Transcript (MANE)", "Coding change", "Protein change", "Variant type")]
        rowsA = [hdr]
        shade = []
        for i, v in enumerate(var, start=1):
            gene_txt = esc(v["gene"]) + ('<br/><font color="#b3261e"><b>DRIVER GENE</b></font>' if v["driver"] else "")
            rowsA.append([Paragraph(str(i), S), Paragraph(gene_txt, S), Paragraph(f"{esc(v['nm'] or '-')}<br/><i>{esc(v['mane'])}</i>", S), Paragraph(esc(v["c"] or "-"), S), Paragraph(esc(v["p"] or "-"), S), Paragraph(esc(v["vtype"]), S)])
            if v["driver"]:
                shade.append(("BACKGROUND", (0, i), (-1, i), lightred))
        ta = LongTable(rowsA, colWidths=[8 * mm, 24 * mm, 38 * mm, 36 * mm, 36 * mm, 38 * mm], repeatRows=1)
        ta.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.4, grey), ("VALIGN", (0, 0), (-1, -1), "TOP")] + shade))
        story.extend([ta, Spacer(1, 8)])

        if ctx["paired"]:
            heads = ("#", "Gene", "Chr", "Start", "End", "Ref", "Alt", "Tumor VAF", "Tumor depth", "Normal VAF", "Normal depth")
            widths = [7, 19, 11, 22, 22, 17, 17, 16, 16, 16, 17]
        else:
            heads = ("#", "Gene", "Chr", "Start", "End", "Ref", "Alt", "VAF", "Depth")
            widths = [8, 24, 14, 28, 28, 24, 24, 15, 15]
        rowsB = [[Paragraph(h, SB) for h in heads]]
        shade = []
        for i, v in enumerate(var, start=1):
            cells = [str(i), v["gene"], v["chr"], v["start"], v["end"], v["ref"], v["alt"]]
            cells += [v["t_vaf"], v["t_dp"], v["n_vaf"], v["n_dp"]] if ctx["paired"] else [v["t_vaf"], v["t_dp"]]
            if v["driver"]:
                cells[1] = esc(v["gene"]) + '<br/><font color="#b3261e"><b>DRIVER GENE</b></font>'
                shade.append(("BACKGROUND", (0, i), (-1, i), lightred))
                rowsB.append([Paragraph(c if k == 1 else esc(c), S) for k, c in enumerate(cells)])
            else:
                rowsB.append([Paragraph(esc(c), S) for c in cells])
        tb = LongTable(rowsB, colWidths=[w * mm for w in widths], repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.4, grey), ("VALIGN", (0, 0), (-1, -1), "TOP")] + shade))
        story.append(tb)
    else:
        story.append(Paragraph("No rare exonic or splice-site variants were reported.", N))

    story.append(Spacer(1, 10))
    if ctx.get("has_germline_section"):
        g_hits = ctx.get("germline_driver_hits") or {}
        g_vars = ctx.get("germline_variants") or []
        g_panel = ctx.get("germline_panel") or GERMLINE_PANEL
        g_src = ctx.get("germline_source_label") or ctx["sample_id"]
        story.append(Paragraph(f"Germline findings (sample: {esc(g_src)})", H2))
        story.append(Paragraph("Parallel germline HaplotypeCaller analysis (rare exonic and splice-site variants; synonymous SNVs excluded).", S))
        story.append(Spacer(1, 4))
        if g_hits:
            g_drows = [[Paragraph(h, SB) for h in ("Gene", "Variant found", "Primary class", "Key biological pathway", "Functional impact")]]
            for gene, vars_ in g_hits.items():
                cls, path, imp = g_panel[gene]
                vtxt = "<br/>".join(esc(f"#{n}: {c or '-'} / {p or '-'}") for n, c, p in vars_)
                g_drows.append([Paragraph(f"<b>{esc(gene)}</b>", S), Paragraph(vtxt, S), Paragraph(esc(cls), S), Paragraph(esc(path), S), Paragraph(esc(imp), S)])
            gdt = LongTable(g_drows, colWidths=[18 * mm, 45 * mm, 28 * mm, 42 * mm, 47 * mm], repeatRows=1)
            gdt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), red), ("GRID", (0, 0), (-1, -1), 0.4, grey), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, lightred])]))
            story.extend([gdt, Spacer(1, 6)])
        else:
            story.append(Paragraph("No variant was detected in the germline predisposition genes assessed.", N))
            story.append(Spacer(1, 4))

        story.append(Paragraph(f"Germline variants reported ({len(g_vars)})", NB))
        story.append(Spacer(1, 3))
        if g_vars:
            ghdr = [Paragraph(h, SB) for h in ("#", "Gene", "Transcript (MANE)", "Coding change", "Protein change", "Variant type", "VAF", "Depth")]
            grows = [ghdr]
            gshade = []
            for i, v in enumerate(g_vars, start=1):
                gene_txt = esc(v["gene"]) + ('<br/><font color="#b3261e"><b>GERMLINE DRIVER</b></font>' if v["driver"] else "")
                grows.append([
                    Paragraph(str(i), S),
                    Paragraph(gene_txt, S),
                    Paragraph(f"{esc(v['nm'] or '-')}<br/><i>{esc(v['mane'])}</i>", S),
                    Paragraph(esc(v["c"] or "-"), S),
                    Paragraph(esc(v["p"] or "-"), S),
                    Paragraph(esc(v["vtype"]), S),
                    Paragraph(esc(v.get("t_vaf", "")), S),
                    Paragraph(esc(v.get("t_dp", "")), S),
                ])
                if v["driver"]:
                    gshade.append(("BACKGROUND", (0, i), (-1, i), lightred))
            gt = LongTable(grows, colWidths=[7 * mm, 22 * mm, 33 * mm, 30 * mm, 30 * mm, 32 * mm, 13 * mm, 13 * mm], repeatRows=1)
            gt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("GRID", (0, 0), (-1, -1), 0.4, grey), ("VALIGN", (0, 0), (-1, -1), "TOP")] + gshade))
            story.append(gt)
        else:
            story.append(Paragraph("No rare non-synonymous germline variants were reported.", N))
        story.append(Spacer(1, 10))

    combined_hits = {**ctx["driver_hits"], **(ctx.get("germline_driver_hits") or {})}
    if combined_hits:
        parts = [f"{gene} ({'; '.join((c or p or 'variant') for _, c, p in vars_)})" for gene, vars_ in combined_hits.items()]
        head = "POSITIVE: driver gene alteration(s) detected"
        body = (
            f"Alteration(s) were found in: {esc('; '.join(parts))}. This finding does not by itself establish a diagnosis "
            "and must be interpreted by a qualified professional together with clinical and pathological information."
        )
        col, bg = red, lightred
    else:
        head = "NEGATIVE: no driver gene alteration detected"
        body = (
            "No alteration was detected in the driver genes assessed. A negative result does not exclude cancer; "
            "it must be interpreted together with clinical and pathological findings."
        )
        col, bg = green, colors.HexColor("#e6f4ea")
    box = Table([[Paragraph(f'<font color="{col.hexval().replace("0x", "#")}"><b>{head}</b></font>', NB)], [Paragraph(body, N)]], colWidths=[180 * mm])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, col), ("BACKGROUND", (0, 0), (-1, -1), bg), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8)]))
    story.append(KeepTogether([box]))

    os.makedirs(os.path.dirname(pdf_path) or ".", exist_ok=True)
    doc = SimpleDocTemplate(pdf_path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=18 * mm, title=f"OraRaksha report {ctx['sample_id']}", author="OraRaksha")
    doc.build(story, canvasmaker=NumberedCanvas)


def _parse_variant_rows(
    rows: list[dict[str, str]],
    panel_dict: dict[str, tuple[str, str, str]],
    mane: dict[str, str] | None,
    paired: bool,
    drop_synonymous: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, list[tuple[int, str, str]]]]:
    variants: list[dict[str, Any]] = []
    driver_hits: dict[str, list[tuple[int, str, str]]] = {}
    for r in rows:
        ex = (r.get("ExonicFunc.refGene") or "").strip().lower()
        syn = ex == "synonymous snv"
        if drop_synonymous and syn:
            continue
        trs = transcripts_for(r)
        genes = row_genes(r, trs)
        hit_genes = [g for g in genes if g in panel_dict]
        gene = hit_genes[0] if hit_genes else (genes[0] if genes else "-")
        tr, nm, label, _ = pick_transcript(trs, gene, mane)
        driver = bool(hit_genes) and not (IGNORE_SYNONYMOUS_FOR_DRIVER and syn)
        v: dict[str, Any] = {
            "gene": gene,
            "nm": nm,
            "mane": label,
            "c": tr["c"] if tr else "",
            "p": tr["p"] if tr else "",
            "vtype": variant_type_words(r),
            "driver": driver,
            "chr": r.get("Chr", ""),
            "start": r.get("Start", ""),
            "end": r.get("End", ""),
            "ref": r.get("Ref", ""),
            "alt": r.get("Alt", ""),
        }
        if paired:
            v.update({"t_vaf": r.get("Tumor_VAF", ""), "t_dp": r.get("Tumor_DP", ""), "n_vaf": r.get("Normal_VAF", ""), "n_dp": r.get("Normal_DP", "")})
        else:
            v.update({"t_vaf": r.get("VAF", ""), "t_dp": r.get("DP", "")})
        variants.append(v)
        if driver:
            driver_hits.setdefault(gene, []).append((len(variants), v["c"], v["p"]))
    return variants, driver_hits


def generate_report_from_files(
    final_csv: str,
    pdf_out: str,
    prefix: str,
    query_sample: str,
    analysis_mode: str,
    project_name: str,
    tumor_bam: str,
    normal_bam: str = "",
    normal_label: str = "",
    bed_file: str = "",
    patients_tsv: str = "",
    mane_file: str = "",
    mi_root: str = "",
    samtools_bin: str = "samtools",
    germline_csv: str = "",
) -> bool:
    if not os.path.exists(final_csv):
        return False
    paired = analysis_mode == "somatic_paired"
    panel_dict = GERMLINE_PANEL if analysis_mode == "germline" else SOMATIC_PANEL
    mane = load_mane(mane_file)
    patients = dict(read_rows(patients_tsv, ("sample_id", "patient_name"))) if patients_tsv else {}

    with open(final_csv, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    variants, driver_hits = _parse_variant_rows(
        rows,
        panel_dict,
        mane,
        paired=paired,
        drop_synonymous=(analysis_mode == "germline"),
    )

    has_germline_section = bool(germline_csv and os.path.exists(germline_csv) and analysis_mode != "germline")
    germline_variants: list[dict[str, Any]] = []
    germline_driver_hits: dict[str, list[tuple[int, str, str]]] = {}
    if has_germline_section:
        with open(germline_csv, newline="", encoding="utf-8") as gfh:
            g_rows = list(csv.DictReader(gfh))
        germline_variants, germline_driver_hits = _parse_variant_rows(
            g_rows,
            GERMLINE_PANEL,
            mane,
            paired=False,
            drop_synonymous=True,
        )

    t_cov, t_mq = sample_qc_metrics(tumor_bam, bed_file or None, os.path.join(mi_root, query_sample) if mi_root else "", samtools_bin=samtools_bin)
    n_cov = n_mq = None
    if paired and normal_bam:
        n_cov, n_mq = sample_qc_metrics(normal_bam, bed_file or None, os.path.join(mi_root, normal_label) if mi_root and normal_label else "", samtools_bin=samtools_bin)

    sid, pname = lookup_patient(patients, query_sample)
    if sid is None and prefix != query_sample:
        sid, pname = lookup_patient(patients, prefix)

    labels = {
        "somatic_paired": "Somatic (tumor + matched normal) & Germline",
        "somatic_tumoronly": "Somatic (tumor-only) & Germline",
        "germline": "Germline",
    }
    ctx = {
        "sample_id": sid or prefix,
        "patient_name": pname or "Not provided",
        "paired": paired,
        "normal_label": normal_label,
        "project_name": project_name,
        "analysis_label": labels.get(analysis_mode, analysis_mode),
        "t_cov": t_cov,
        "t_mq": t_mq,
        "n_cov": n_cov,
        "n_mq": n_mq,
        "variants": variants,
        "driver_hits": driver_hits,
        "panel": panel_dict,
        "has_germline_section": has_germline_section,
        "germline_variants": germline_variants,
        "germline_driver_hits": germline_driver_hits,
        "germline_panel": GERMLINE_PANEL,
        "germline_source_label": normal_label if paired and normal_label else (sid or prefix),
    }
    build_patient_pdf(pdf_out, ctx)
    return True


def main() -> None:
    p = argparse.ArgumentParser(description="Generate OraRaksha clinical PDF report.")
    p.add_argument("--final-csv", required=True)
    p.add_argument("--germline-csv", default="")
    p.add_argument("--pdf-out", required=True)
    p.add_argument("--prefix", required=True)
    p.add_argument("--query-sample", required=True)
    p.add_argument("--analysis-mode", required=True, choices=["somatic_paired", "somatic_tumoronly", "germline"])
    p.add_argument("--project-name", default="OraRaksha Project")
    p.add_argument("--tumor-bam", default="")
    p.add_argument("--normal-bam", default="")
    p.add_argument("--normal-label", default="")
    p.add_argument("--bed-file", default="")
    p.add_argument("--patients-tsv", default="")
    p.add_argument("--mane-file", default="")
    p.add_argument("--mi-root", default="")
    p.add_argument("--samtools", default="samtools")
    args = p.parse_args()
    ok = generate_report_from_files(
        final_csv=args.final_csv,
        germline_csv=args.germline_csv,
        pdf_out=args.pdf_out,
        prefix=args.prefix,
        query_sample=args.query_sample,
        analysis_mode=args.analysis_mode,
        project_name=args.project_name,
        tumor_bam=args.tumor_bam,
        normal_bam=args.normal_bam,
        normal_label=args.normal_label,
        bed_file=args.bed_file,
        patients_tsv=args.patients_tsv,
        mane_file=args.mane_file,
        mi_root=args.mi_root,
        samtools_bin=args.samtools,
    )
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
