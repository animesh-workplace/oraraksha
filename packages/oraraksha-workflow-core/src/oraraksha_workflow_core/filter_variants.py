"""Filter annotated variants for rare (<1% 1000G) exonic/splicing calls ranked by VAF."""
from __future__ import annotations

import argparse
import csv

G1000_TAGS = [
    "1000g2015aug_all",
    "1000g2015aug_afr",
    "1000g2015aug_amr",
    "1000g2015aug_eas",
    "1000g2015aug_eur",
    "1000g2015aug_sas",
]
KEEP_FUNC = {"exonic", "splicing", "exonic;splicing"}


def _num(s: str | None) -> float | None:
    try:
        return float(s) if s is not None else None
    except (TypeError, ValueError):
        return None


def filter_annotated_csv(
    annotated_csv: str,
    subset_csv: str,
    final_csv: str,
    paired: bool,
    drop_synonymous: bool = False,
) -> int:
    with open(annotated_csv, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        fields = rd.fieldnames or []
        rows = list(rd)

    kept = []
    for r in rows:
        mx = 0.0
        for t in G1000_TAGS:
            v = _num(r.get(t, ""))
            if v is not None and v > mx:
                mx = v
        if mx >= 0.01:
            continue
        kept.append(r)

    with open(subset_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(kept)

    sel = [r for r in kept if (r.get("Func.refGene", "") or "").strip().lower() in KEEP_FUNC]
    if drop_synonymous:
        sel = [r for r in sel if (r.get("ExonicFunc.refGene", "") or "").strip().lower() != "synonymous snv"]
    vcol = "Tumor_VAF" if paired else "VAF"

    def key(r: dict[str, str]) -> tuple[int, float]:
        v = _num(r.get(vcol, ""))
        return (1, 0.0) if v is None else (0, -v)

    sel.sort(key=key)
    with open(final_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(sel)
    return len(sel)


def main() -> None:
    p = argparse.ArgumentParser(description="Filter annotated variant CSV for rare exonic/splicing variants.")
    p.add_argument("--input-csv", required=True)
    p.add_argument("--subset-csv", required=True)
    p.add_argument("--final-csv", required=True)
    p.add_argument("--paired", action="store_true")
    p.add_argument("--drop-synonymous", action="store_true")
    args = p.parse_args()
    filter_annotated_csv(args.input_csv, args.subset_csv, args.final_csv, args.paired, drop_synonymous=args.drop_synonymous)


if __name__ == "__main__":
    main()
