---
name: metric-drift-detector
description: Find business metrics (revenue, active users, churn, AOV, conversion) that are defined differently across SQL and dbt model files, and explain exactly how the definitions differ (filters, DISTINCT, aggregation, source table). Use when numbers disagree between dashboards, before a metric review or board deck, when auditing a dbt project or analytics repo for inconsistent KPIs, or to add a CI check that blocks new metric drift. Not for writing new metric definitions from scratch or for analyzing A/B test results.
---

# Metric Drift Detector

When two dashboards show different "revenue", the cause is usually two SQL definitions that quietly differ. This skill finds those differences with a deterministic script and gives a plain-English explanation of each one.

## Workflow

1. **Locate the SQL.** Ask for the repo or folder if it isn't obvious. Typical locations: `models/`, `analyses/`, `sql/`, dashboard query exports.
2. **Run the scanner** (read-only, stdlib Python, no network):
   ```bash
   python "${CLAUDE_SKILL_DIR}/scripts/drift.py" <path> --json
   ```
   - The same metric under different names → add `--alias revenue=gross_revenue,total_revenue`
   - Focus on a few KPIs → add `--metric revenue --metric active_users`
3. **Explain the results.** For each drifting metric, give:
   - the variants with their `file:line` locations
   - each difference in business terms (for example, "the exec dashboard includes refunded orders; finance excludes them and also drops test orders")
   - which variant looks canonical and why. Mark this as a recommendation for the metric owner to confirm, not a fact.
4. **Offer next steps.** Options: a canonical definition, a list of files to change, or the CI gate below. Don't edit SQL files unless the user asks.

## CI gate
```bash
python scripts/drift.py models/ --fail-on-drift   # exits 1 when drift is found
```

## Rules
- Report only what the script found. Don't invent definitions or business intent.
- The parser is heuristic. If a file has unusual SQL (dynamic SQL, heavy macros, nested window logic), say it may be under-reported and read those files directly.
- Identical names with identical logic are reported as consistent. Don't flag them.
- Line numbers point to the start of the SELECT that contains the metric.

## Limits (v0.1)
- Reads `.sql` files only. LookML, DAX and MetricFlow YAML are on the roadmap.
- Compares the aggregate, DISTINCT, measured expression, first FROM table, WHERE predicates and CASE WHEN / FILTER conditions. It does not follow JOIN semantics or upstream CTE filters.
