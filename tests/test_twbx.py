"""Tableau is not available here, so the packaged workbook is validated structurally."""

import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from build import tables
from freight import generate, twbx

USER_NS = "{http://www.tableausoftware.com/xml/user}"


@pytest.fixture(scope="module")
def pkg(tmp_path_factory):
    ds = generate.build()
    sh, ln, _ = tables(ds)
    path = tmp_path_factory.mktemp("t") / "wb.twbx"
    twbx.write(path, sh, ln)
    return zipfile.ZipFile(path)


@pytest.fixture(scope="module")
def root(pkg):
    names = [n for n in pkg.namelist() if n.endswith(".twb")]
    assert len(names) == 1 and "/" not in names[0], "exactly one .twb at the package root"
    return ET.fromstring(pkg.read(names[0]))


def test_workbook_header(root):
    assert root.tag == "workbook" and root.get("version") == "18.1"


def test_each_connection_points_at_a_packaged_csv_with_matching_columns(pkg, root):
    for ds in root.iter("datasource"):
        conn = ds.find("connection")
        if conn is None:
            continue  # worksheet references
        tc = conn.find(".//named-connection/connection")
        assert tc.get("class") == "textscan"
        member = f"{tc.get('directory')}/{tc.get('filename')}"
        assert member in pkg.namelist(), member
        header = next(csv.reader(io.StringIO(pkg.read(member).decode())))
        declared = [c.get("name") for c in conn.find("relation/columns")]
        assert declared == header
        rel = conn.find("relation")
        assert rel.get("connection") == conn.find(".//named-connection").get("name")
        recs = [r.findtext("remote-name") for r in conn.iter("metadata-record")]
        assert recs == header


def _fields(root):
    out = {}
    for ds in root.find("datasources"):
        cols = {c.get("name") for c in ds.findall("column")}
        out[ds.get("name")] = cols
    return out


def test_calculations_only_reference_known_fields(root):
    fields = _fields(root)
    for ds in root.find("datasources"):
        for col in ds.findall("column"):
            calc = col.find("calculation")
            if calc is None:
                continue
            for ref in re.findall(r"\[[^\]]+\]", calc.get("formula")):
                assert ref in fields[ds.get("name")], (col.get("caption"), ref)


def test_every_shelf_and_encoding_resolves(root):
    fields = _fields(root)
    sheets = root.find("worksheets").findall("worksheet")
    assert {s.get("name") for s in sheets} == set(twbx.SHEETS)
    for ws in sheets:
        deps = ws.find(".//datasource-dependencies")
        ds = deps.get("datasource")
        cols = {c.get("name") for c in deps.findall("column")}
        assert cols <= fields[ds], ws.get("name")
        inst = {}
        for ci in deps.findall("column-instance"):
            assert ci.get("column") in cols
            inst[ci.get("name")] = ci
        refs = []
        for shelf in ("rows", "cols"):
            text = ws.find(f".//{shelf}").text or ""
            refs += re.findall(r"\[([^\]]+)\]\.(\[[^\]]+\])", text)
        for e in ws.find(".//encodings"):
            refs += re.findall(r"\[([^\]]+)\]\.(\[[^\]]+\])", e.get("column"))
        for f in ws.iter("filter"):
            refs += re.findall(r"\[([^\]]+)\]\.(\[[^\]]+\])", f.get("column"))
            g = f.find("groupfilter")
            assert g.get("level") in inst and g.get(f"{USER_NS}ui-domain") == "database"
        assert refs, ws.get("name")
        for d, name in refs:
            assert d == ds and name in inst, (ws.get("name"), name)


def test_dashboards_and_windows(root):
    sheets = {s.get("name") for s in root.find("worksheets")}
    for db in root.find("dashboards"):
        names = [z.get("name") for z in db.iter("zone") if z.get("name")]
        assert names and set(names) <= sheets
    windows = {w.get("name") for w in root.find("windows")}
    assert windows == sheets | {d.get("name") for d in root.find("dashboards")}


def test_no_absolute_paths_or_personal_details(pkg):
    xml = pkg.read([n for n in pkg.namelist() if n.endswith(".twb")][0]).decode()
    assert "/Users/" not in xml and "@" not in xml.replace("xmlns:user", "")
