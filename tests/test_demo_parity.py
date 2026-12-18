"""The browser demo (demo/engine.js) must give the same answer as scripts/drift.py.

Needs Node.js on PATH; skipped otherwise.
"""
import json, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import drift  # noqa: E402

ROOT = os.path.dirname(HERE)
ENGINE = os.path.join(ROOT, "demo", "engine.js")
INDEX = os.path.join(ROOT, "demo", "index.html")
REPO = os.path.join(HERE, "fixtures", "repo")
NODE = shutil.which("node")

EXTRA = {
    "a.sql": "select sum(amount) as revenue, count(*) filter (where plan = 'pro') as pro_users from billing.orders where region = 'us' and (a = 1 or b = 2) order by 1",
    "z/b.sql": "SELECT SUM(net_amount) AS revenue, approx_count_distinct(user_id) as \"Pro Users\" FROM orders WHERE region='us' GROUP BY 1",
    "m/c.sql": "{% set x = 1 %}\nselect max(ts) as last_seen, avg(price) over (partition by id) as over from {{ source('raw', 'events') }} -- trailing\nwhere {{ var('cond') }} limit 5",
    "m/d.sql": "/* multi\nline */\nwith t as (select min(ts) as last_seen from events where kind = 'x')\nselect count(distinct case when ok and paid then id end) as paid_users from t",
}


def node_run(files, aliases=None, only=None):
    code = ("const e=require(process.argv[1]);const a=JSON.parse(process.argv[2]);"
            "process.stdout.write(JSON.stringify(e.run(a.files,a.aliases,a.only)))")
    out = subprocess.run([NODE, "-e", code, ENGINE, json.dumps({"files": files, "aliases": aliases or {}, "only": only})],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def py_run(root, aliases=None, only=None):
    rep, cons, n, m = drift.analyze(drift.scan(root), aliases, only)
    return {"drift": rep, "consistent": cons, "definitions_scanned": n, "metric_names": m}


def read_tree(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root).replace(os.sep, "/")] = open(p, encoding="utf-8").read()
    return out


@unittest.skipUnless(NODE, "node not installed")
class TestParity(unittest.TestCase):
    def check(self, root, aliases=None, only=None):
        self.assertEqual(node_run(read_tree(root), aliases, only), py_run(root, aliases, only))

    def test_fixture_repo(self):
        self.check(REPO)

    def test_aliases_and_metric_filter(self):
        self.check(REPO, {"revenue": ["gross_revenue"]})
        self.check(REPO, None, ["aov"])
        self.check(REPO, {"rev": ["revenue", "gross_revenue"]}, ["rev", "active_customers"])

    def test_tricky_sql(self):
        with tempfile.TemporaryDirectory() as t:
            for p, s in EXTRA.items():
                os.makedirs(os.path.dirname(os.path.join(t, p)), exist_ok=True)
                open(os.path.join(t, p), "w", encoding="utf-8").write(s)
            self.check(t)
            self.check(t, {"revenue": ["pro_users"]})


class TestDemoSamples(unittest.TestCase):
    def test_samples_match_fixtures(self):
        html = open(INDEX, encoding="utf-8").read()
        samples = {m.group(1): m.group(2) for m in
                   re.finditer(r'<script type="text/plain" data-file="([^"]+)">\n(.*?)</script>', html, re.S)}
        self.assertEqual(samples, read_tree(REPO))



class TestBuilt(unittest.TestCase):
    def test_index_is_built_from_template(self):
        sys.path.insert(0, os.path.join(ROOT, "demo"))
        import build_demo
        self.assertEqual(open(INDEX, encoding="utf-8").read(), build_demo.build(), "run python3 demo/build_demo.py")

    def test_skill_script_matches(self):
        a = open(os.path.join(ROOT, "scripts", "drift.py"), encoding="utf-8").read()
        b = open(os.path.join(ROOT, "skill", "metric-drift-detector", "scripts", "drift.py"), encoding="utf-8").read()
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
