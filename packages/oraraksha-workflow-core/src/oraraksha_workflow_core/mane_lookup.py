"""NCBI MANE transcript lookup and variant-type formatting."""
from __future__ import annotations

import gzip
import os
import re

VARIANT_TYPE_MAP = {
    "nonsynonymous snv": "Missense (amino-acid change)",
    "synonymous snv": "Synonymous (no amino-acid change)",
    "stopgain": "Stop-gain (truncating)",
    "stoploss": "Stop-loss (extended protein)",
    "startloss": "Start-loss (initiation codon lost)",
    "frameshift deletion": "Frameshift deletion",
    "frameshift insertion": "Frameshift insertion",
    "frameshift substitution": "Frameshift substitution",
    "nonframeshift deletion": "In-frame deletion",
    "nonframeshift insertion": "In-frame insertion",
    "nonframeshift substitution": "In-frame substitution",
}


def load_mane(path: str | None) -> dict[str, str] | None:
    """Return dict base RefSeq accession -> MANE status, or None if file missing."""
    if not path or not os.path.exists(path):
        return None
    op = gzip.open if path.endswith(".gz") else open
    mane: dict[str, str] = {}
    try:
        with op(path, "rt", encoding="utf-8", errors="replace") as fh:
            header: list[str] | None = None
            i_nm = i_st = 0
            for line in fh:
                line = line.rstrip("\n")
                if not line:
                    continue
                if header is None:
                    header = [h.lstrip("#") for h in line.split("\t")]
                    if "RefSeq_nuc" not in header or "MANE_status" not in header:
                        return {}
                    i_nm, i_st = header.index("RefSeq_nuc"), header.index("MANE_status")
                    continue
                c = line.split("\t")
                if len(c) > max(i_nm, i_st):
                    mane[c[i_nm].split(".")[0]] = c[i_st]
    except Exception:
        return {}
    return mane


def transcripts_for(row: dict[str, str]) -> list[dict[str, str]]:
    """List of dicts: gene, nm, c, p from AAChange.refGene or GeneDetail.refGene."""
    out: list[dict[str, str]] = []
    aa = (row.get("AAChange.refGene") or "").strip()
    if aa and aa != ".":
        for item in aa.split(","):
            f = item.split(":")
            if len(f) >= 4 and f[1].startswith(("NM_", "NR_")):
                out.append(
                    {
                        "gene": f[0],
                        "nm": f[1],
                        "c": f[3] if len(f) > 3 else "",
                        "p": f[4] if len(f) > 4 else "",
                    }
                )
    if not out:
        gd = (row.get("GeneDetail.refGene") or "").strip()
        gene = (row.get("Gene.refGene") or "").split(";")[0].split(",")[0]
        if gd and gd != ".":
            for item in re.split(r"[;,]", gd):
                f = item.split(":")
                if len(f) >= 3 and f[0].startswith(("NM_", "NR_")):
                    out.append({"gene": gene, "nm": f[0], "c": f[2], "p": ""})
    return out


def pick_transcript(
    trs: list[dict[str, str]], gene: str, mane: dict[str, str] | None
) -> tuple[dict[str, str] | None, str, str, str]:
    cand = [t for t in trs if t["gene"] == gene] or trs
    if not cand:
        return None, "", "", ""
    if mane is None:
        t = cand[0]
        return t, t["nm"], "MANE file missing", ""

    def rank(t: dict[str, str]) -> int:
        st = mane.get(t["nm"].split(".")[0])
        return 0 if st == "MANE Select" else 1 if st == "MANE Plus Clinical" else 2

    best = sorted(cand, key=rank)[0]
    r = rank(best)
    label = "MANE Select" if r == 0 else "MANE Plus Clinical" if r == 1 else "non-MANE"
    return best, best["nm"], label, ""


def variant_type_words(row: dict[str, str]) -> str:
    func = (row.get("Func.refGene") or "").strip().lower()
    ex = (row.get("ExonicFunc.refGene") or "").strip().lower()
    base = VARIANT_TYPE_MAP.get(ex, ex.capitalize() if ex and ex != "." else "")
    if "splicing" in func:
        return (base + " + splice-site") if base else "Splice-site variant"
    return base or "Variant"


def row_genes(row: dict[str, str], trs: list[dict[str, str]]) -> list[str]:
    genes: list[str] = []
    for t in trs:
        if t["gene"] not in genes:
            genes.append(t["gene"])
    for g in re.split(r"[;,]", row.get("Gene.refGene") or ""):
        g = g.strip()
        if g and g != "." and g not in genes:
            genes.append(g)
    return genes
