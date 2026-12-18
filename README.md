# metric-drift-detector

**Two dashboards, two "revenue" numbers, one meeting wasted.** This Claude skill finds every place a KPI is defined in your SQL and shows exactly where the definitions disagree.

[![ci](https://github.com/Shivjahagirdar/metric-drift-detector/actions/workflows/ci.yml/badge.svg)](https://github.com/Shivjahagirdar/metric-drift-detector/actions/workflows/ci.yml) ![deps](https://img.shields.io/badge/dependencies-none-blue) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

**▶ Try it live:** https://shivjahagirdar.github.io/metric-drift-detector/ (runs in your browser; nothing is uploaded)

```text
## ⚠️ `revenue` has 2 different definitions
Variant 1 (dashboards/exec_kpis.sql:2): SUM(amount) AS Revenue
Variant 2 (marts/fct_revenue.sql:3):    sum(amount) as revenue
- filter only in dashboards/exec_kpis.sql: status in('completed','refunded')
- filter only in marts/fct_revenue.sql:   is_test=false
```

## Why this exists
Most metric skills help you *write* a definition. This one checks the definitions you already have, with deterministic code instead of a prompt:

| | Prompt-only skills | metric-drift-detector |
|---|---|---|
| Finds existing definitions across files | Depends on the model | ✅ Script scans every `.sql` |
| Same result on every run | ❌ | ✅ |
| Structural diff (filters, DISTINCT, table) | Free text | ✅ Listed per difference |
| CI gate | ❌ | ✅ `--fail-on-drift` |
| Network, credentials, warehouse access | Varies | None: reads local files only |

## Install
Download `metric-drift-detector-skill.zip` from the [latest release](https://github.com/Shivjahagirdar/metric-drift-detector/releases/latest) and upload it in Claude's settings, or:
```bash
npx skills add Shivjahagirdar/metric-drift-detector --skill metric-drift-detector --agent claude-code
```
Or copy `skill/metric-drift-detector/` into `~/.claude/skills/`.

## Use
In Claude Code: *"Why do revenue numbers differ between our exec dashboard and finance models?"* or *"Audit models/ for metric drift."*

You can also run the script directly (Python 3.10+, standard library only):
```bash
python scripts/drift.py models/                                    # Markdown report
python scripts/drift.py models/ --json                             # JSON output
python scripts/drift.py models/ --alias revenue=gross_revenue,net_rev
python scripts/drift.py models/ --fail-on-drift                    # exit 1 in CI
```

## What it compares
For every aggregate column with an alias (`SUM / COUNT / AVG / MIN / MAX / approx_count_distinct`), it compares:
- the aggregation and DISTINCT
- the measured expression
- the first FROM table
- WHERE predicates
- `CASE WHEN` and `FILTER (WHERE …)` conditions

It handles comments and dbt `{{ ref() }}` / `{{ source() }}`.

## Live demo
`demo/engine.js` is a line-for-line JavaScript port of `scripts/drift.py`. `tests/test_demo_parity.py` runs both on the fixtures plus tricky SQL and checks they return identical JSON.

## Limits (honest)
The parser is heuristic, not a full SQL parser. It doesn't follow JOIN semantics or filters inherited from upstream CTEs. v0.1 reads `.sql` files only.

## Roadmap
- [ ] dbt MetricFlow YAML and LookML measures
- [ ] Filters inherited from CTEs
- [ ] GitHub Action with PR comments

## Testing
```bash
python -m unittest discover -s tests -v   # 19 tests; the parity tests need Node.js
```

MIT © Shivani Jahagirdar. Built with the Claude Skill Factory.
