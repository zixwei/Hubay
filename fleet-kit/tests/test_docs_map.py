"""Docs map contract: docs/README.md indexes every Markdown doc under
docs/ exactly once, and every relative link in it resolves, so a new
doc cannot land unregistered (or a renamed doc leave a dead link)
silently. Same-PR rule is stated in docs/README.md maintenance rules.

Run:  python -m pytest tests/test_docs_map.py -q
"""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
DOCS = os.path.join(ROOT, "docs")
MAP = os.path.join(DOCS, "README.md")


def _map_text():
    with open(MAP, encoding="utf-8") as fh:
        return fh.read()


def _doc_files():
    out = []
    for base, _dirs, files in os.walk(DOCS):
        for name in files:
            if name.endswith(".md"):
                rel = os.path.relpath(os.path.join(base, name), DOCS)
                if rel != "README.md":
                    out.append(rel.replace(os.sep, "/"))
    return sorted(out)


def _map_links():
    return re.findall(r"\]\(([^)]+)\)", _map_text())


def test_every_doc_indexed_exactly_once():
    links = [l for l in _map_links() if l.endswith(".md")
             and not l.startswith("..")]
    assert sorted(links) == _doc_files()


def test_all_relative_links_resolve():
    for link in _map_links():
        if link.startswith(("http://", "https://", "#")):
            continue
        target = os.path.normpath(os.path.join(DOCS, link.split("#")[0]))
        assert os.path.exists(target), f"dead link in docs map: {link}"
