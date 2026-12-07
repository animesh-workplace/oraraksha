"""Convert ANNOVAR-annotated VCF into structured OraRaksha CSV."""
from __future__ import annotations

import argparse
import csv
import re
import shlex
import subprocess

ANNOT_TAGS = [
    "Func.refGene",
    "ExonicFunc.refGene",
    "AAChange.refGene",
    "Gene.refGene",
    "GeneDetail.refGene",
    "CLNSIG",
    "1000g2015aug_all",
    "1000g2015aug_afr",
    "1000g2015aug_amr",
    "1000g2015aug_eas",
    "1000g2015aug_eur",
    "1000g2015aug_sas",
    "AF",
    "AF_popmax",
    "non_cancer_AF_popmax",
]


def _unescape(s: str) -> str:
    return s.replace("\\x3b", ";").replace("\\x3d", "=")


def ad_parts(ad: str) -> tuple[int | str, int | str]:
    """'r,a1,a2' -> (ref, alt1) ints or ('', '')."""
    try:
        v = [int(x) for x in ad.split(",")]
        return v[0], v[1]
    except (ValueError, IndexError, AttributeError):
        return "", ""


def vaf_from(ref: int | str, alt: int | str) -> str:
    if ref == "" or alt == "":
        return ""
    assert isinstance(ref, int) and isinstance(alt, int)
    tot = ref + alt
    return f"{alt / tot:.4f}" if tot else ""


def _sample_block(fmt_names: list[str], line: str) -> dict[str, object]:
    vals = line.split("\t")
    d = dict(zip(fmt_names, vals))
    ref, alt = ad_parts(d.get("AD", ""))
    return {
        "GT": d.get("GT", "."),
        "DP": d.get("DP", "."),
        "AD_Ref": ref,
        "AD_Alt": alt,
        "VAF": vaf_from(ref, alt),
        "SB": d.get("SB", "."),
    }


def vcf_header_ids(vcf: str, bcftools_bin: str = "bcftools") -> tuple[set[str], set[str]]:
    res = subprocess.run(
        [bcftools_bin, "view", "-h", vcf],
        capture_output=True,
        text=True,
        check=False,
    )
    info = set(re.findall(r"^##INFO=<ID=([^,>]+)", res.stdout, re.M))
    fmt = set(re.findall(r"^##FORMAT=<ID=([^,>]+)", res.stdout, re.M))
    return info, fmt


def query_bcftools(vcf: str, sample: str, fmt_str: str, bcftools_bin: str = "bcftools") -> list[str] | None:
    cmd = f"{shlex.quote(bcftools_bin)} query -s {shlex.quote(sample)} -f {shlex.quote(fmt_str)} {shlex.quote(vcf)}"
    res = subprocess.run(cmd, shell=True, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return None
    return [ln for ln in res.stdout.split("\n") if ln != ""]


def vcf_to_csv(
    vcf: str,
    out_csv: str,
    prefix: str,
    t_sm: str,
    n_sm: str | None = None,
    bcftools_bin: str = "bcftools",
) -> int | None:
    """Convert annotated VCF to CSV. Returns variant row count or None on failure."""
    info_ids, fmt_ids = vcf_header_ids(vcf, bcftools_bin=bcftools_bin)
    present_info = [t for t in ANNOT_TAGS + ["FS", "SOR"] if t in info_ids]
    base_fields = ["%CHROM", "%POS", "%REF", "%ALT", "%FILTER"] + ["%INFO/" + t for t in present_info]
    fmt_names = [n for n in ("GT", "DP", "AD", "SB") if n in fmt_ids]
    fmt_part = "[" + "\\t".join("%" + n for n in fmt_names) + "]" if fmt_names else ""
    main_fmt = "\\t".join(base_fields + ([fmt_part] if fmt_part else [])) + "\\n"
    main = query_bcftools(vcf, t_sm, main_fmt, bcftools_bin=bcftools_bin)
    if main is None:
        return None

    normal: list[str] | None = None
    if n_sm:
        normal = (
            query_bcftools(vcf, n_sm, fmt_part + "\\n", bcftools_bin=bcftools_bin)
            if fmt_part
            else [""] * len(main)
        )
        if normal is None or len(normal) != len(main):
            normal = normal or []
            normal += [""] * (len(main) - len(normal))

    ann_cols = ANNOT_TAGS
    block = ["GT", "DP", "AD_Ref", "AD_Alt", "VAF", "SB"]
    if n_sm:
        header = (
            ["SampleID", "Chr", "Start", "End", "Ref", "Alt", "FILTER"]
            + ann_cols
            + ["Tumor_" + b for b in block]
            + ["Normal_" + b for b in block]
            + ["FS", "SOR"]
        )
    else:
        header = (
            ["SampleID", "Chr", "Start", "End", "Ref", "Alt", "FILTER"]
            + ann_cols
            + block
            + ["FS", "SOR"]
        )

    nbase = len(base_fields)
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for i, line in enumerate(main):
            vals = line.split("\t")
            chrom, pos, ref, alt, filt = vals[0], vals[1], vals[2], vals[3], vals[4]
            info = {
                t: _unescape(vals[5 + k]) if 5 + k < len(vals) else ""
                for k, t in enumerate(present_info)
            }
            fmt_vals = "\t".join(vals[nbase:])
            try:
                end: int | str = int(pos) + len(ref) - 1
            except ValueError:
                end = pos
            row: list[object] = [prefix, chrom, pos, end, ref, alt, filt]
            row += [
                "" if info.get(t, ".") == "." and t in ("FS", "SOR") else info.get(t, "")
                for t in ann_cols
            ]
            sb = _sample_block(fmt_names, fmt_vals)
            row += [sb[b] for b in block]
            if n_sm and normal is not None:
                nb = _sample_block(fmt_names, normal[i])
                row += [nb[b] for b in block]
            row += [info.get("FS", ""), info.get("SOR", "")]
            w.writerow(row)
    return len(main)


def main() -> None:
    p = argparse.ArgumentParser(description="Convert ANNOVAR multianno VCF to OraRaksha CSV.")
    p.add_argument("--vcf", required=True)
    p.add_argument("--out-csv", required=True)
    p.add_argument("--prefix", required=True)
    p.add_argument("--tumor-sample", required=True)
    p.add_argument("--normal-sample", default="")
    p.add_argument("--bcftools", default="bcftools")
    args = p.parse_args()
    count = vcf_to_csv(
        args.vcf,
        args.out_csv,
        args.prefix,
        args.tumor_sample,
        n_sm=args.normal_sample or None,
        bcftools_bin=args.bcftools,
    )
    if count is None:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
