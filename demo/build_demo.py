"""Build demo/index.html from demo/template.html plus the fixture repo (the sample files).

Run: python3 demo/build_demo.py   (tests/test_demo_parity.py checks the samples match the fixtures)
"""
import html
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(os.path.dirname(HERE), "tests", "fixtures", "repo")


def build() -> str:
    paths = []
    for d, dirs, files in os.walk(REPO):
        dirs.sort()
        paths += [os.path.join(d, f) for f in sorted(files)]
    blocks = []
    for p in paths:
        rel = os.path.relpath(p, REPO).replace(os.sep, "/")
        text = open(p, encoding="utf-8").read()
        assert "</script" not in text.lower()
        blocks.append(f'<script type="text/plain" data-file="{html.escape(rel)}">\n{text}</script>')
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
        return f.read().replace("<!--SAMPLES-->", "\n".join(blocks))


if __name__ == "__main__":
    with open(os.path.join(HERE, "index.html"), "w", encoding="utf-8") as f:
        f.write(build())
    print("wrote demo/index.html")
