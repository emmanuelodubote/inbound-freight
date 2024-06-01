"""Write the Tableau packaged workbook (.twbx): a zip with the .twb XML and its data as CSV.

The XML follows the structure of workbooks saved by Tableau 2021.1 (format version 18.1), as in the
test assets of Tableau's own Document API (github.com/tableau/document-api-python): federated
datasources over text-file (textscan) connections, worksheets with datasource-dependencies,
column-instances and shelves, dashboards built from zones, and one window per sheet.
Tableau is not available where this is built, so tests/test_twbx.py validates the structure instead.
"""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape, quoteattr

import pandas as pd

DATA_DIR = "Data/Inbound Freight"
REMOTE = {"string": 129, "integer": 20, "real": 5, "date": 133}

SHIP_COLS = ["shipment_id", "ship_date", "month", "lane_id", "vendor_id", "vendor", "origin_city", "origin_lat",
             "origin_lon", "dc", "dc_city", "dc_lat", "dc_lon", "mode", "weight_lbs", "pallets", "miles",
             "linehaul_cost", "contract_cost", "accessorial_cost", "accessorial_type", "total_cost", "transit_days",
             "on_time"]
LANE_COLS = ["lane_id", "lane_label", "vendor", "origin_city", "dc_city", "origin_lat", "origin_lon", "miles",
             "shipments", "spend", "ftl_cpm", "ltl_cwt", "ftl_contract_cost", "breakeven_lbs", "avg_weekly_ltl_lbs",
             "weeks_qualifying", "modeled_saving", "candidate"]

# Datasources: (name, caption, file, columns)
SHIP = ("federated.inbound_shipments", "Shipments", "shipments.csv")
LANE = ("federated.inbound_lanes", "Lanes", "lanes.csv")

# Calculated fields: name, caption, datatype, role, type, formula
CALCS = {
    SHIP[0]: [
        ("Calculation_1001", "FTL linehaul", "real", "measure", "quantitative",
         'IF [mode] = "FTL" THEN [linehaul_cost] END'),
        ("Calculation_1002", "FTL miles", "real", "measure", "quantitative", 'IF [mode] = "FTL" THEN [miles] END'),
        ("Calculation_1003", "FTL cost per mile", "real", "measure", "quantitative",
         "SUM([Calculation_1001]) / SUM([Calculation_1002])"),
        ("Calculation_1004", "LTL cost per cwt", "real", "measure", "quantitative",
         'SUM(IF [mode] = "LTL" THEN [linehaul_cost] END) / (SUM(IF [mode] = "LTL" THEN [weight_lbs] END) / 100)'),
        ("Calculation_1005", "Cost per lb", "real", "measure", "quantitative", "SUM([total_cost]) / SUM([weight_lbs])"),
        ("Calculation_1006", "Billed vs contract", "real", "measure", "quantitative",
         "SUM([Calculation_1001]) / SUM(IF [mode] = \"FTL\" THEN [contract_cost] END)"),
        ("Calculation_1007", "On-time rate", "real", "measure", "quantitative", "AVG([on_time])"),
    ],
    LANE[0]: [],
}


def _dtype(s: pd.Series) -> str:
    if pd.api.types.is_integer_dtype(s):
        return "integer"
    if pd.api.types.is_float_dtype(s):
        return "real"
    if s.name == "ship_date":
        return "date"
    return "string"


def _role(name: str, dtype: str) -> tuple[str, str]:
    if name.endswith("_lat") or name.endswith("_lon") or name in ("month",):
        return ("dimension", "quantitative") if name != "month" else ("dimension", "ordinal")
    if dtype in ("integer", "real") and not name.endswith("_id"):
        return "measure", "quantitative"
    return "dimension", "nominal"


def _semantic(name: str) -> str:
    return {"origin_lat": " semantic-role='[Geographical].[Latitude]'",
            "origin_lon": " semantic-role='[Geographical].[Longitude]'",
            "dc_lat": " semantic-role='[Geographical].[Latitude]'",
            "dc_lon": " semantic-role='[Geographical].[Longitude]'"}.get(name, "")


def datasource_xml(ds, df: pd.DataFrame) -> str:
    name, caption, file = ds
    conn = f"textscan.{name.split('.')[1]}"
    table = f"[{file.replace('.', '#')}]"
    cols = "\n".join(f"            <column datatype='{_dtype(df[c])}' name={quoteattr(c)} ordinal='{i}' />"
                     for i, c in enumerate(df.columns))
    meta = "\n".join(
        f"""          <metadata-record class='column'>
            <remote-name>{escape(c)}</remote-name>
            <remote-type>{REMOTE[_dtype(df[c])]}</remote-type>
            <local-name>[{escape(c)}]</local-name>
            <parent-name>{escape(table)}</parent-name>
            <remote-alias>{escape(c)}</remote-alias>
            <ordinal>{i}</ordinal>
            <local-type>{_dtype(df[c])}</local-type>
            <aggregation>{'Sum' if _role(c, _dtype(df[c]))[0] == 'measure' else 'Count'}</aggregation>
            <contains-null>true</contains-null>
          </metadata-record>""" for i, c in enumerate(df.columns))
    fields = []
    for c in df.columns:
        dt = _dtype(df[c])
        role, typ = _role(c, dt)
        fields.append(f"      <column datatype='{dt}' name='[{c}]' role='{role}' type='{typ}'{_semantic(c)} />")
    for cname, cap, dt, role, typ, formula in CALCS[name]:
        fields.append(f"      <column caption={quoteattr(cap)} datatype='{dt}' name='[{cname}]' role='{role}' "
                      f"type='{typ}'>\n        <calculation class='tableau' formula={quoteattr(formula)} />\n"
                      f"      </column>")
    return f"""    <datasource caption={quoteattr(caption)} inline='true' name='{name}' version='18.1'>
      <connection class='federated'>
        <named-connections>
          <named-connection caption={quoteattr(caption)} name='{conn}'>
            <connection class='textscan' directory={quoteattr(DATA_DIR)} filename={quoteattr(file)} password='' server='' />
          </named-connection>
        </named-connections>
        <relation connection='{conn}' name={quoteattr(file)} table={quoteattr(table)} type='table'>
          <columns character-set='UTF-8' header='yes' locale='en_US' separator=','>
{cols}
          </columns>
        </relation>
        <metadata-records>
{meta}
        </metadata-records>
      </connection>
{chr(10).join(fields)}
    </datasource>"""


# Worksheets: name -> (datasource, rows, cols, mark, encodings {kind: instance}, filters)
# An instance is (derivation, column, suffix) -> rendered as [deriv:column:suffix]
def inst(deriv: str, column: str, suffix: str) -> str:
    return f"[{deriv}:{column}:{suffix}]"


SHEETS = {
    "Lane Map": (SHIP[0], [("avg", "origin_lat", "qk")], [("avg", "origin_lon", "qk")], "Circle",
                 {"size": ("sum", "total_cost", "qk"), "color": ("none", "mode", "nk"),
                  "lod": ("none", "origin_city", "nk")}, None),
    "Spend by DC and Mode": (SHIP[0], [("none", "dc_city", "nk")], [("sum", "total_cost", "qk")], "Bar",
                             {"color": ("none", "mode", "nk")}, None),
    "Cost per Mile by Lane": (LANE[0], [("none", "lane_label", "nk")], [("sum", "ftl_cpm", "qk")], "Bar", {}, None),
    "LTL vs FTL Breakeven": (LANE[0], [("sum", "avg_weekly_ltl_lbs", "qk")], [("sum", "breakeven_lbs", "qk")],
                             "Circle", {"color": ("none", "candidate", "nk"), "lod": ("none", "lane_label", "nk")}, None),
    "Vendor Rate Trend": (SHIP[0], [("usr", "Calculation_1006", "qk")], [("tmn", "ship_date", "qk")], "Line",
                          {"color": ("none", "vendor", "nk")}, None),
    "Consolidation Candidates": (LANE[0], [("none", "lane_label", "nk"), ("none", "vendor", "nk")], [], "Text",
                                 {"text": ("sum", "modeled_saving", "qk")},
                                 ("none", "candidate", "nk", "Yes")),
}
DERIV = {"none": "None", "sum": "Sum", "avg": "Avg", "usr": "User", "tmn": "Month-Trunc"}
DASHBOARDS = {
    "Inbound Freight Overview": ["Lane Map", "Spend by DC and Mode", "Cost per Mile by Lane"],
    "LTL Consolidation": ["LTL vs FTL Breakeven", "Consolidation Candidates", "Vendor Rate Trend"],
}


def _col_meta(ds_name: str, frames: dict, column: str) -> tuple[str, str, str]:
    df = frames[ds_name]
    if column in df.columns:
        dt = _dtype(df[column])
        role, typ = _role(column, dt)
        return dt, role, typ
    for cname, _, dt, role, typ, _ in CALCS[ds_name]:
        if cname == column:
            return dt, role, typ
    raise KeyError(column)


def worksheet_xml(name: str, frames: dict, captions: dict) -> str:
    ds, rows, cols, mark, enc, flt = SHEETS[name]
    used = list(rows) + list(cols) + list(enc.values()) + ([flt[:3]] if flt else [])
    deps, seen = [], set()
    for deriv, column, suffix in used:
        dt, role, typ = _col_meta(ds, frames, column)
        if column not in seen:
            calc = next((c for c in CALCS[ds] if c[0] == column), None)
            if calc:
                deps.append(f"            <column caption={quoteattr(calc[1])} datatype='{dt}' name='[{column}]' "
                            f"role='{role}' type='{typ}'>\n              <calculation class='tableau' "
                            f"formula={quoteattr(calc[5])} />\n            </column>")
            else:
                deps.append(f"            <column datatype='{dt}' name='[{column}]' role='{role}' type='{typ}' />")
            seen.add(column)
        ctype = {"qk": "quantitative", "nk": "nominal", "ok": "ordinal"}[suffix]
        deps.append(f"            <column-instance column='[{column}]' derivation='{DERIV[deriv]}' "
                    f"name='{inst(deriv, column, suffix)}' pivot='key' type='{ctype}' />")
    deps = list(dict.fromkeys(deps))
    ref = lambda t: f"[{ds}].{inst(*t)}"  # noqa: E731
    encodings = "\n".join(f"              <{k} column='{ref(v)}' />" for k, v in enc.items())
    filt = ""
    if flt:
        d, c, s, member = flt
        filt = (f"\n        <filter class='categorical' column='{ref((d, c, s))}'>\n"
                f"          <groupfilter function='member' level='{inst(d, c, s)}' member='&quot;{member}&quot;' "
                f"user:ui-domain='database' user:ui-enumeration='inclusive' user:ui-marker='enumerate' />\n"
                f"        </filter>")
    shelf = lambda items: " / ".join(ref(t) for t in items)  # noqa: E731
    return f"""    <worksheet name={quoteattr(name)}>
      <table>
        <view>
          <datasources>
            <datasource caption={quoteattr(captions[ds])} name='{ds}' />
          </datasources>
          <datasource-dependencies datasource='{ds}'>
{chr(10).join(deps)}
          </datasource-dependencies>{filt}
          <aggregation value='true' />
        </view>
        <style />
        <panes>
          <pane>
            <view>
              <breakdown value='auto' />
            </view>
            <mark class='{mark}' />
            <encodings>
{encodings}
            </encodings>
          </pane>
        </panes>
        <rows>{shelf(rows)}</rows>
        <cols>{shelf(cols)}</cols>
      </table>
    </worksheet>"""


def dashboard_xml(name: str, sheets: list[str]) -> str:
    w = 100000 // len(sheets)
    zones = "\n".join(f"          <zone h='98000' id='{i + 2}' name={quoteattr(s)} w='{w - 800}' x='{800 + i * w}' y='1000' />"
                      for i, s in enumerate(sheets))
    return f"""    <dashboard name={quoteattr(name)}>
      <style />
      <size maxheight='800' maxwidth='1400' minheight='800' minwidth='1400' />
      <zones>
        <zone h='100000' id='1' type='layout-basic' w='100000' x='0' y='0'>
{zones}
        </zone>
      </zones>
    </dashboard>"""


def window_xml(name: str, cls: str) -> str:
    return f"    <window class='{cls}' name={quoteattr(name)} />"


def workbook_xml(frames: dict) -> str:
    captions = {SHIP[0]: SHIP[1], LANE[0]: LANE[1]}
    dss = "\n".join(datasource_xml(ds, frames[ds[0]]) for ds in (SHIP, LANE))
    sheets = "\n".join(worksheet_xml(n, frames, captions) for n in SHEETS)
    boards = "\n".join(dashboard_xml(n, s) for n, s in DASHBOARDS.items())
    windows = "\n".join([window_xml(n, "dashboard") for n in DASHBOARDS] + [window_xml(n, "worksheet") for n in SHEETS])
    return f"""<?xml version='1.0' encoding='utf-8' ?>

<workbook original-version='18.1' source-build='2021.1.0 (20211.21.0320.1853)' source-platform='mac' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <preferences>
    <preference name='ui.encoding.shelf.height' value='24' />
    <preference name='ui.shelf.height' value='26' />
  </preferences>
  <datasources>
{dss}
  </datasources>
  <worksheets>
{sheets}
  </worksheets>
  <dashboards>
{boards}
  </dashboards>
  <windows source-height='30'>
{windows}
  </windows>
</workbook>
"""


def write(path, shipments: pd.DataFrame, lanes: pd.DataFrame, twb_name="Inbound_Freight_2024.twb") -> str:
    frames = {SHIP[0]: shipments[SHIP_COLS], LANE[0]: lanes[LANE_COLS]}
    xml = workbook_xml(frames)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(twb_name, xml)
        for (_, _, file), key in ((SHIP, SHIP[0]), (LANE, LANE[0])):
            buf = io.StringIO()
            frames[key].to_csv(buf, index=False)
            z.writestr(f"{DATA_DIR}/{file}", buf.getvalue())
    return xml
