"""Fails if the README's headline numbers drift from results/summary.json."""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    readme = open(os.path.join(ROOT, "README.md")).read()
    summary = json.load(open(os.path.join(ROOT, "results", "summary.json")))
    return readme, summary


def table_rows(readme):
    block = readme.split("<!-- headline:start -->")[1].split("<!-- headline:end -->")[0]
    rows = re.findall(r"^\|\s*`([a-z0-9_]+)`\s*\|\s*([^|]+?)\s*\|", block, re.M)
    return [(k, v) for k, v in rows]


def test_headline_table_matches_summary():
    readme, summary = load()
    rows = table_rows(readme)
    assert len(rows) >= 10
    for key, val in rows:
        assert key in summary, key
        assert str(summary[key]) == val, (key, summary[key], val)


def test_every_number_in_findings_is_in_table():
    readme, summary = load()
    allowed = {v for _, v in table_rows(readme)}
    block = readme.split("<!-- findings:start -->")[1].split("<!-- findings:end -->")[0]
    nums = re.findall(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)%?", block)
    extra = {"11", "10", "8", "2.02", "5", "30", "6", "00"}  # day window, form names, times
    for n in nums:
        n = n.replace(",", "")
        assert n in allowed or n in extra, f"README finding number {n} not in headline table"
