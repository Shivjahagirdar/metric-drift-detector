#!/usr/bin/env python3
"""metric-drift-detector: find the same metric defined differently across SQL files.

Stdlib only. Heuristic SQL parsing (not a full parser). See README for limits.

Usage:
  python drift.py PATH [--alias canon=a,b] [--metric NAME ...] [--json] [--fail-on-drift]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field, asdict

AGG_RE = re.compile(r"\b(count|sum|avg|min|max|approx_count_distinct)\s*\(", re.I)
CLAUSE_END = r"\b(group\s+by|order\s+by|having|limit|qualify|window|union|intersect|except)\b"
SKIP_DIRS = {".git", "node_modules", "target", "dbt_packages", ".venv", "venv", "__pycache__"}


@dataclass
class Definition:
    metric: str
    alias: str
    file: str
    line: int
    agg: str
    distinct: bool
    expr: str
    table: str
    filters: list = field(default_factory=list)
    raw: str = ""

    def signature(self):
        return (self.agg, self.distinct, self.expr, self.table, tuple(sorted(self.filters)))


# ---------- text helpers ----------

def strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", "", sql)
    return sql


def strip_jinja(sql: str) -> str:
    sql = re.sub(r"\{\{\s*(?:ref|source)\(\s*(?:'[^']*'\s*,\s*)?'([^']+)'\s*\)\s*\}\}", r"\1", sql)
    sql = re.sub(r"\{%.*?%\}", " ", sql, flags=re.S)
    sql = re.sub(r"\{\{.*?\}\}", "jinja_expr", sql, flags=re.S)
    return sql


def norm(s: str) -> str:
    s = re.sub(r"\s+", " ", s.strip().lower())
    s = re.sub(r"\s*([(),=<>!+\-*/])\s*", r"\1", s)
    s = re.sub(r'["`\[\]]', "", s)
    return s


def norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def split_top(s: str, sep_re: str) -> list[str]:
    """Split on a regex separator only at paren depth 0 and outside quotes."""
    parts, depth, start, i, q = [], 0, 0, 0, None
    pat = re.compile(sep_re, re.I)
    while i < len(s):
        c = s[i]
        if q:
            if c == q:
                q = None
        elif c in "'\"":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0:
            m = pat.match(s, i)
            if m and m.end() > i:
                parts.append(s[start:i])
                start = i = m.end()
                continue
        i += 1
    parts.append(s[start:])
    return [p for p in (x.strip() for x in parts) if p]


def find_top(s: str, word_re: str, start: int = 0) -> int:
    """Index of first depth-0 match of word_re at/after start, or -1."""
    depth, q = 0, None
    pat = re.compile(word_re, re.I)
    for i in range(start, len(s)):
        c = s[i]
        if q:
            if c == q:
                q = None
            continue
        if c in "'\"":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and pat.match(s, i) and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] == "_")):
            return i
    return -1


# ---------- extraction ----------

def select_blocks(stmt: str):
    """Yield (select_list, from_onwards, offset) for every SELECT (incl. CTE bodies)."""
    for m in re.finditer(r"\bselect\b", stmt, re.I):
        body = stmt[m.end():]
        # limit body to the enclosing parenthesis level
        depth, end = 0, len(body)
        for i, c in enumerate(body):
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    end = i
                    break
                depth -= 1
        body = body[:end]
        f = find_top(body, r"from\b")
        if f < 0:
            continue
        yield body[:f], body[f + 4:], m.start()


def parse_from(rest: str):
    tbl = re.match(r"\s*([A-Za-z_][\w.]*)", rest)
    table = tbl.group(1).split(".")[-1].lower() if tbl else "?"
    w = find_top(rest, r"where\b")
    filters = []
    if w >= 0:
        tail = rest[w + 5:]
        e = find_top(tail, CLAUSE_END)
        clause = tail[:e] if e >= 0 else tail
        filters = [norm(p) for p in split_top(clause, r"\band\b")]
    return table, filters


def parse_item(item: str):
    """Return (alias, agg, distinct, expr, inline_filters) or None if not an aggregate metric."""
    m = re.match(r"(?s)(.*?)\s+(?:as\s+)?([A-Za-z_][\w]*|\"[^\"]+\")\s*$", item.strip(), re.I)
    if not m:
        return None
    expr, alias = m.group(1).strip(), m.group(2).strip('"')
    if not AGG_RE.search(expr) or alias.lower() in {"end", "over"}:
        return None
    a = AGG_RE.search(expr)
    agg = a.group(1).lower()
    inner_start = a.end()
    depth, j = 1, inner_start
    while j < len(expr) and depth:
        depth += {"(": 1, ")": -1}.get(expr[j], 0)
        j += 1
    inner = expr[inner_start:j - 1]
    distinct = bool(re.match(r"\s*distinct\b", inner, re.I)) or agg == "approx_count_distinct"
    inner = re.sub(r"^\s*distinct\s+", "", inner, flags=re.I)
    inline = []
    cw = re.match(r"(?is)\s*case\s+when\s+(.*?)\s+then\s+(.*?)\s+(?:else\s+.*?\s+)?end\s*$", inner)
    if cw:
        inline = [norm(p) for p in split_top(cw.group(1), r"\band\b")]
        inner = cw.group(2)
    fw = re.search(r"(?is)filter\s*\(\s*where\s+(.*)\)\s*$", expr[j:])
    if fw:
        inline += [norm(p) for p in split_top(fw.group(1), r"\band\b")]
    return alias, agg, distinct, norm(inner) or "*", inline


def extract(path: str, root: str):
    with open(path, encoding="utf-8", errors="replace") as fh:
        original = fh.read()
    sql = strip_jinja(strip_comments(original))
    rel = os.path.relpath(path, root)
    out = []
    for sel, rest, off in select_blocks(sql):
        table, filters = parse_from(rest)
        for item in split_top(sel, r","):
            p = parse_item(item)
            if not p:
                continue
            alias, agg, distinct, expr, inline = p
            line = sql[:off].count("\n") + 1
            out.append(Definition(
                metric=norm_name(alias), alias=alias, file=rel, line=line, agg=agg,
                distinct=distinct, expr=expr, table=table,
                filters=sorted(set(filters + inline)), raw=re.sub(r"\s+", " ", item.strip())[:200],
            ))
    return out


def scan(root: str):
    defs = []
    if os.path.isfile(root):
        return extract(root, os.path.dirname(root) or ".")
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            if f.lower().endswith(".sql"):
                defs.extend(extract(os.path.join(d, f), root))
    return defs


# ---------- comparison ----------

def diff_pair(a: Definition, b: Definition):
    reasons = []
    if a.agg != b.agg:
        reasons.append(f"aggregation: {a.agg.upper()} vs {b.agg.upper()}")
    if a.distinct != b.distinct:
        reasons.append(f"distinct: {a.distinct} vs {b.distinct}")
    if a.expr != b.expr:
        reasons.append(f"measured expression: `{a.expr}` vs `{b.expr}`")
    if a.table != b.table:
        reasons.append(f"source table: `{a.table}` vs `{b.table}`")
    fa, fb = set(a.filters), set(b.filters)
    for f in sorted(fa - fb):
        reasons.append(f"filter only in {a.file}: `{f}`")
    for f in sorted(fb - fa):
        reasons.append(f"filter only in {b.file}: `{f}`")
    return reasons


def analyze(defs, aliases=None, only=None):
    amap = {}
    for canon, names in (aliases or {}).items():
        for n in names + [canon]:
            amap[norm_name(n)] = norm_name(canon)
    groups = {}
    for d in defs:
        d.metric = amap.get(d.metric, d.metric)
        groups.setdefault(d.metric, []).append(d)
    if only:
        wanted = {amap.get(norm_name(m), norm_name(m)) for m in only}
        groups = {k: v for k, v in groups.items() if k in wanted}
    report = []
    for metric, ds in sorted(groups.items()):
        variants = {}
        for d in ds:
            variants.setdefault(d.signature(), []).append(d)
        if len(variants) < 2:
            continue
        vs = list(variants.values())
        base = vs[0][0]
        report.append({
            "metric": metric,
            "variant_count": len(vs),
            "variants": [[asdict(d) for d in v] for v in vs],
            "differences": [{"against": f"{v[0].file}:{v[0].line}", "base": f"{base.file}:{base.line}",
                             "reasons": diff_pair(base, v[0])} for v in vs[1:]],
        })
    consistent = sorted(k for k, v in groups.items() if len({d.signature() for d in v}) == 1 and len(v) > 1)
    return report, consistent, len(defs), len(groups)


def to_markdown(report, consistent, n_defs, n_metrics):
    lines = ["# Metric Drift Report", "",
             f"Scanned **{n_defs}** aggregate definitions across **{n_metrics}** metric names.", "",
             f"- Drifting metrics: **{len(report)}**",
             f"- Consistent metrics defined in more than one place: **{len(consistent)}**", ""]
    for r in report:
        lines += [f"## ⚠️ `{r['metric']}` has {r['variant_count']} different definitions", ""]
        for i, v in enumerate(r["variants"], 1):
            locs = ", ".join(f"{d['file']}:{d['line']}" for d in v)
            lines.append(f"**Variant {i}** ({locs}): `{v[0]['raw']}`")
        lines.append("")
        for d in r["differences"]:
            lines.append(f"Differences, {d['base']} vs {d['against']}:")
            lines += [f"- {x}" for x in d["reasons"]]
            lines.append("")
    if consistent:
        lines += ["## ✅ Consistent", "", ", ".join(f"`{c}`" for c in consistent), ""]
    if not report:
        lines += ["No drift found.", ""]
    return "\n".join(lines)


def parse_aliases(vals):
    out = {}
    for v in vals or []:
        if "=" not in v:
            raise SystemExit(f"--alias expects canon=a,b (got {v!r})")
        k, rhs = v.split("=", 1)
        out[k.strip()] = [x.strip() for x in rhs.split(",") if x.strip()]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Find metrics defined differently across SQL files.")
    ap.add_argument("path")
    ap.add_argument("--alias", action="append", help="canon=name1,name2 (treat names as one metric)")
    ap.add_argument("--metric", action="append", help="only report these metrics")
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--fail-on-drift", action="store_true", help="exit 1 if drift found (CI)")
    a = ap.parse_args(argv)
    if not os.path.exists(a.path):
        print(f"error: path not found: {a.path}", file=sys.stderr)
        return 2
    report, consistent, n_defs, n_metrics = analyze(scan(a.path), parse_aliases(a.alias), a.metric)
    if a.json:
        print(json.dumps({"drift": report, "consistent": consistent,
                          "definitions_scanned": n_defs, "metric_names": n_metrics}, indent=2))
    else:
        print(to_markdown(report, consistent, n_defs, n_metrics))
    return 1 if (a.fail_on_drift and report) else 0


if __name__ == "__main__":
    sys.exit(main())
