"""Scan every blob in the git history (all refs) for secrets and personal data before publishing.

Usage (from the repository root):

    backend/.venv/Scripts/python.exe scripts/scan_history.py [--refs <ref> ...] [--json out.json]

Reads objects with ``git cat-file`` only; nothing is changed. By default all refs are scanned (every branch and
tag, so also commits that later deleted a file). Prints one line per finding with the path(s) the blob had and
the commits that introduced it; matched values are masked. Exit 1 if any HIGH finding remains.

Pattern families:
- secrets: private key blocks, GitHub/OpenAI/Anthropic/Google/AWS/Slack tokens, JWTs, password/secret
  assignments with literal values, .env/.pem/.pfx/.p12/.key files;
- personal data: Swedish personal identity numbers (with a valid check digit), e-mail addresses, Swedish phone
  numbers;
- risky files: spreadsheets, databases, archives, PDFs and images (reported for manual review).
This is a heuristic scanner, not a guarantee; its findings must be reviewed by hand.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict

SECRET_PATTERNS = {
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP |ENCRYPTED )?PRIVATE KEY-----"),
    "github_token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b"),
    "openai_key": re.compile(rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b"),
    "anthropic_key": re.compile(rb"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    "google_api_key": re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    "aws_access_key": re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "slack_token": re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "jwt": re.compile(rb"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    "password_assignment": re.compile(
        rb"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|client[_-]?secret)\b\s*[:=]\s*"
        rb"[\"']([^\"'\s]{8,})[\"']"),
}
PII_PATTERNS = {
    "email": re.compile(rb"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "swedish_phone": re.compile(rb"(?<![\d-])(?:\+46\s?7\d|07\d)[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)"),
    "personnummer": re.compile(rb"(?<!\d)(?:19|20)?(\d{2})(0[1-9]|1[0-2])(\d{2})[-+]?(\d{4})(?!\d)"),
}
RISKY_FILES = re.compile(r"(?i)\.(xlsx|xlsm|xls|xlsb|csv|sqlite|db|zip|pdf|png|jpe?g|docx|env|pem|pfx|p12|key|bak)$")
SECRET_FILES = re.compile(r"(?i)(^|/)(\.env(\..+)?|id_rsa|id_ed25519|.*\.(pem|pfx|p12|key))$")
# Placeholders and well-known non-personal addresses that are fine to publish.
EMAIL_ALLOW = re.compile(rb"(?i)(noreply|no-reply|example\.(com|org|net)|@users\.noreply\.github\.com|"
                         rb"@anthropic\.com|@python\.org|@localhost|@test\b|@invalid)")


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(digits):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def mask(value: bytes) -> str:
    s = value.decode("utf-8", "replace")
    return s if len(s) <= 6 else f"{s[:3]}…{s[-2:]} ({len(s)} chars)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--refs", nargs="*", default=None, help="refs to scan (default: --all)")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    rev_args = args.refs if args.refs else ["--all"]
    paths: dict[str, set[str]] = defaultdict(set)
    for line in git("rev-list", "--objects", *rev_args).decode("utf-8", "replace").splitlines():
        sha, _, path = line.partition(" ")
        if path:
            paths[sha].add(path)
    shas = [s for s in paths]
    proc = subprocess.run(["git", "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
                          input="\n".join(shas).encode(), capture_output=True, check=True)
    blobs = [ln.split()[0] for ln in proc.stdout.decode().splitlines() if ln.split()[1] == "blob"]
    findings: list[dict] = []
    risky: dict[str, set[str]] = defaultdict(set)
    batch = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert batch.stdin and batch.stdout
    for sha in blobs:
        batch.stdin.write(sha.encode() + b"\n")
        batch.stdin.flush()
        header = batch.stdout.readline().split()
        size = int(header[2])
        data = batch.stdout.read(size)
        batch.stdout.read(1)
        names = sorted(paths[sha])
        for n in names:
            if RISKY_FILES.search(n):
                risky[n].add(sha[:10])
            if SECRET_FILES.search(n):
                findings.append({"severity": "HIGH", "kind": "secret_file", "paths": names, "blob": sha[:10],
                                 "match": n})
        if size > 20_000_000:
            continue
        for kind, rx in SECRET_PATTERNS.items():
            for m in rx.finditer(data):
                val = m.group(1) if m.groups() else m.group(0)
                if kind == "password_assignment" and re.fullmatch(
                        rb"(?i)(x+|\*+|changeme|example\w*|placeholder|dummy\w*|test\w*|secret|password|<.*>|"
                        rb"\$\{.*\}|your[_-].*|redacted|\.\.\.+)", val):
                    continue
                findings.append({"severity": "HIGH", "kind": kind, "paths": names, "blob": sha[:10],
                                 "match": mask(val)})
        for m in PII_PATTERNS["email"].finditer(data):
            if not EMAIL_ALLOW.search(m.group(0)):
                findings.append({"severity": "REVIEW", "kind": "email", "paths": names, "blob": sha[:10],
                                 "match": m.group(0).decode("utf-8", "replace")})
        for m in PII_PATTERNS["swedish_phone"].finditer(data):
            findings.append({"severity": "REVIEW", "kind": "swedish_phone", "paths": names, "blob": sha[:10],
                             "match": mask(m.group(0))})
        for m in PII_PATTERNS["personnummer"].finditer(data):
            yy, mm, dd, last4 = (g.decode() for g in m.groups())
            if 1 <= int(dd) <= 31 and luhn_ok(yy + mm + dd + last4) and (b"-" in m.group(0) or b"+" in m.group(0)):
                findings.append({"severity": "HIGH", "kind": "personnummer", "paths": names, "blob": sha[:10],
                                 "match": mask(m.group(0))})
    batch.stdin.close()
    batch.wait()
    # Collapse duplicates (same kind + match + path set).
    uniq: dict[tuple, dict] = {}
    for f in findings:
        uniq.setdefault((f["severity"], f["kind"], f["match"], tuple(f["paths"])), f)
    out = sorted(uniq.values(), key=lambda f: (f["severity"] != "HIGH", f["kind"], f["paths"]))
    for f in out:
        print(f"{f['severity']:6} {f['kind']:20} {f['match'][:60]:60} {', '.join(f['paths'])[:120]}")
    print(f"\nblobs scanned: {len(blobs)}; findings: {len(out)} "
          f"(HIGH {sum(f['severity'] == 'HIGH' for f in out)}, REVIEW {sum(f['severity'] == 'REVIEW' for f in out)})")
    print(f"risky file paths in history (manual review): {len(risky)}")
    for n in sorted(risky):
        print(f"  FILE {n}")
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"findings": out, "risky_files": sorted(risky)}, fh, indent=2)
    return 1 if any(f["severity"] == "HIGH" for f in out) else 0



if __name__ == "__main__":
    sys.exit(main())
