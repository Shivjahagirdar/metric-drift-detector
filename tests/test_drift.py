import json, os, subprocess, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import drift  # noqa: E402

REPO = os.path.join(HERE, "fixtures", "repo")
SCRIPT = os.path.join(HERE, "..", "scripts", "drift.py")


class TestParsing(unittest.TestCase):
    def test_finds_all_aggregates(self):
        names = sorted(d.metric for d in drift.scan(REPO))
        self.assertEqual(names, ["active_customers", "active_customers", "aov", "aov",
                                 "gross_revenue", "revenue", "revenue"])

    def test_jinja_ref_and_comments_stripped(self):
        d = [x for x in drift.scan(REPO) if x.file.endswith("fct_revenue.sql") and x.metric == "revenue"][0]
        self.assertEqual(d.table, "orders")
        self.assertIn("status='completed'", d.filters)
        self.assertIn("is_test=false", d.filters)

    def test_case_when_becomes_filter(self):
        d = [x for x in drift.scan(REPO) if x.metric == "gross_revenue"][0]
        self.assertEqual(d.expr, "amount")
        self.assertIn("status='completed'", d.filters)

    def test_filter_where_clause(self):
        p = drift.parse_item("count(*) filter (where plan = 'pro') as pro_users")
        self.assertEqual(p[0], "pro_users")
        self.assertIn("plan='pro'", p[4])

    def test_non_aggregate_ignored(self):
        self.assertIsNone(drift.parse_item("date_trunc('month', x) as month"))


class TestDrift(unittest.TestCase):
    def setUp(self):
        self.report, self.consistent, _, _ = drift.analyze(drift.scan(REPO))
        self.by = {r["metric"]: r for r in self.report}

    def test_revenue_drift_filters(self):
        reasons = " ".join(self.by["revenue"]["differences"][0]["reasons"])
        self.assertIn("is_test=false", reasons)
        self.assertIn("status in('completed','refunded')", reasons)

    def test_distinct_drift(self):
        reasons = self.by["active_customers"]["differences"][0]["reasons"]
        self.assertTrue(any(r.startswith("distinct") for r in reasons))

    def test_identical_is_consistent(self):
        self.assertIn("aov", self.consistent)
        self.assertNotIn("aov", self.by)

    def test_alias_merges_names(self):
        rep, _, _, _ = drift.analyze(drift.scan(REPO), {"revenue": ["gross_revenue"]})
        r = [x for x in rep if x["metric"] == "revenue"][0]
        self.assertEqual(r["variant_count"], 3)

    def test_metric_filter(self):
        rep, _, _, _ = drift.analyze(drift.scan(REPO), only=["aov"])
        self.assertEqual(rep, [])


class TestCLI(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)

    def test_fail_on_drift_exit_code(self):
        self.assertEqual(self.run_cli(REPO, "--fail-on-drift").returncode, 1)
        self.assertEqual(self.run_cli(REPO).returncode, 0)

    def test_json_output(self):
        data = json.loads(self.run_cli(REPO, "--json").stdout)
        self.assertEqual({r["metric"] for r in data["drift"]}, {"revenue", "active_customers"})

    def test_missing_path(self):
        self.assertEqual(self.run_cli("/nope/xyz").returncode, 2)

    def test_markdown(self):
        out = self.run_cli(REPO).stdout
        self.assertIn("# Metric Drift Report", out)
        self.assertIn("`revenue` has 2 different definitions", out)


if __name__ == "__main__":
    unittest.main()
