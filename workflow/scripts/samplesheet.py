"""FASTQ discovery, pairing, and samplesheet / patients TSV validation."""
from __future__ import annotations

import glob
import os
import re

FASTQ_EXT = (".fastq", ".fastq.gz", ".fq", ".fq.gz")
_PAIR_TOKENS = [("_R1", "_R2"), ("_1.", "_2."), (".1.", ".2."), (".1", ".2")]


def list_fastqs(project_dir: str) -> list[str]:
    if not os.path.isdir(project_dir):
        return []
    return sorted(
        os.path.join(project_dir, f)
        for f in os.listdir(project_dir)
        if f.lower().endswith(FASTQ_EXT) and not f.startswith(".")
    )


def _swap_last(name: str, a: str, b: str) -> str | None:
    i = name.rfind(a)
    if i < 0:
        return None
    return name[:i] + b + name[i + len(a) :]


def detect_pairs(files: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (pairs, singles) where pairs is [(r1_path, r2_path)]."""
    by_name = {os.path.basename(f): f for f in files}
    used: set[str] = set()
    pairs: list[tuple[str, str]] = []
    for name in sorted(by_name):
        if name in used:
            continue
        for a, b in _PAIR_TOKENS:
            if a in name:
                partner = _swap_last(name, a, b)
                if partner and partner in by_name and partner != name and partner not in used:
                    pairs.append((by_name[name], by_name[partner]))
                    used.update([name, partner])
                    break

    groups: dict[str, list[tuple[str, str]]] = {}
    for name in sorted(by_name):
        if name in used:
            continue
        m = re.match(r"^(.*?)[._]?(?:R)?([12])(?:[._].*)?$", name)
        if m:
            groups.setdefault(m.group(1), []).append((m.group(2), name))
    for _, items in groups.items():
        nums = sorted(n for n, _ in items)
        if len(items) == 2 and nums == ["1", "2"]:
            r1 = [nm for n, nm in items if n == "1"][0]
            r2 = [nm for n, nm in items if n == "2"][0]
            pairs.append((by_name[r1], by_name[r2]))
            used.update([r1, r2])

    singles = [by_name[n] for n in sorted(by_name) if n not in used]
    return pairs, singles


def pair_sample_id(r1: str) -> str:
    return os.path.basename(r1).split("_R1")[0].split(".")[0]


def fastq_sample_ids(project_dir: str) -> list[str]:
    pairs, singles = detect_pairs(list_fastqs(project_dir))
    ids = [pair_sample_id(r1) for r1, _ in pairs]
    ids += [os.path.basename(s).split(".")[0] for s in singles]
    return sorted(set(ids))


def _clean_cell(s: str) -> str:
    return s.strip().strip("\"'").strip()


def parse_two_columns(text_in: str, expected: tuple[str, str]) -> tuple[list[tuple[str, str]] | None, str | None]:
    """Strict two-column TSV/CSV parser. Returns (rows, error_message)."""
    raw = (text_in or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln for ln in raw.split("\n") if ln.strip()]
    if not lines:
        return None, "the file is empty"
    delim = "\t" if "\t" in lines[0] else ","
    header = [_clean_cell(c).lower() for c in lines[0].split(delim)]
    if header != list(expected):
        sep_label = "TAB" if delim == "\t" else ","
        return None, (
            f"the first line must be the header '{sep_label.join(expected)}' "
            f"(found '{' | '.join(header)}')"
        )
    rows: list[tuple[str, str]] = []
    for n, ln in enumerate(lines[1:], start=2):
        cells = [_clean_cell(c) for c in ln.split(delim)]
        if len(cells) != 2 or not all(cells):
            return None, f"line {n} must contain exactly two non-empty values"
        rows.append((cells[0], cells[1]))
    if not rows:
        return None, "the file has no data rows"
    return rows, None


def parse_samplesheet(text_in: str) -> tuple[list[tuple[str, str]] | None, str | None]:
    rows, err = parse_two_columns(text_in, ("tumor_id", "normal_id"))
    if err or rows is None:
        return None, err
    seen: set[str] = set()
    for t, n in rows:
        if t == n:
            return None, f"tumor_id and normal_id are the same ('{t}')"
        if t in seen:
            return None, f"duplicate tumor_id '{t}'"
        seen.add(t)
    return rows, None


def parse_patients(text_in: str) -> tuple[list[tuple[str, str]] | None, str | None]:
    rows, err = parse_two_columns(text_in, ("sample_id", "patient_name"))
    if err or rows is None:
        return None, err
    seen: set[str] = set()
    for s, _ in rows:
        if s in seen:
            return None, f"duplicate sample_id '{s}'"
        seen.add(s)
    return rows, None


def normalized_text(header: tuple[str, str], rows: list[tuple[str, str]]) -> str:
    return "\t".join(header) + "\n" + "".join(f"{a}\t{b}\n" for a, b in rows)


def match_fastq_id(sheet_id: str, fastq_ids: list[str]) -> str | None:
    if sheet_id in fastq_ids:
        return sheet_id
    cands = [f for f in fastq_ids if f.startswith(sheet_id + "_")]
    if len(cands) == 1:
        return cands[0]
    return None


def check_pairs_against_fastq(rows: list[tuple[str, str]], fastq_ids: list[str]) -> str | None:
    """Return None if every id matches, else an actionable error string."""
    problems: list[str] = []
    for t, n in rows:
        for label, v in (("tumor_id", t), ("normal_id", n)):
            if match_fastq_id(v, fastq_ids) is None:
                problems.append(f"{label} '{v}'")
    if not problems:
        return None
    found = ", ".join(fastq_ids) if fastq_ids else "none"
    return (
        f"These samplesheet ids do not match the uploaded FASTQ files: {', '.join(problems)}. "
        f"FASTQ sample ids found: {found}"
    )


def read_rows(path: str, header: tuple[str, str]) -> list[tuple[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as fh:
        rows, _ = parse_two_columns(fh.read(), header)
    return rows or []


def find_sample_bam(bam_dir: str, key: str) -> tuple[str | None, str | None]:
    exact = os.path.join(bam_dir, f"{key}.sorted.bam")
    if os.path.exists(exact):
        return exact, key
    cands = sorted(glob.glob(os.path.join(bam_dir, glob.escape(key) + "_*.sorted.bam")))
    if len(cands) == 1:
        return cands[0], os.path.basename(cands[0])[: -len(".sorted.bam")]
    return None, None
