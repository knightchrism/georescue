"""Scripted visualization loop: one stdio client driving GeoRescue + RustGIS.

Run:  PATH=~/.local/bin:$PATH uv run python viz_demo/run_demo.py
The PLAN below is hard-coded: inspect, snapshot, repair, snapshot again.
"""
import base64, json, csv, sys
from pathlib import Path
import geopandas as gpd, pandas as pd
from shapely import wkt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "viz_demo"))
from georescue import query_server as qs
from stdio_rpc import StdioClient
D = ROOT / "viz_demo"; DATA = D / "data"; SNAP = D / "snapshots"; OUT = D / "out"
CFG = str(ROOT / "configs/columbia_fl.yaml")
TARGETS = {"invalid": ["04384-000"], "overlap": ["02305-005", "02272-052"]}
LOG = []

def log(step, **kw):
    LOG.append({"step": step, **kw}); print(f"[{step}]", json.dumps(kw, default=str)[:400])

def build_subset():
    """Real parcels around the target IDs (full county is 38 MB; RustGIS is fine with it but keep demo fast)."""
    DATA.mkdir(parents=True, exist_ok=True)
    full = gpd.read_file(ROOT / "data/real/columbia_parcels.geojson")
    m = full.to_crs(2238)
    keep = []
    for ids in TARGETS.values():
        area = m[m.PARCEL_ID.isin(ids)].buffer(1500).union_all()   # ~450 m around
        keep.append(m.intersects(area))
    sub = full[pd.concat(keep, axis=1).any(axis=1)]
    p = DATA / "demo_parcels.gpkg"; sub.to_file(p, driver="GPKG"); return p, len(sub)

def issues_layer(parcels_path):
    """Issue geometries (overlap pieces from geometry_wkt in EPSG:2238, else the parcel) -> GeoJSON 4326."""
    from georescue import pipeline
    gdf, iss, _, _ = pipeline.run_inspect(str(parcels_path), CFG)
    iss = iss[iss.check.isin(["geometry_invalid", "overlap", "sliver_polygon", "gap"])].copy()
    par = gpd.read_file(parcels_path).set_index("PARCEL_ID")
    geoms = []
    for _, r in iss.iterrows():
        if isinstance(r.geometry_wkt, str) and r.geometry_wkt:
            geoms.append(gpd.GeoSeries([wkt.loads(r.geometry_wkt)], crs=2238).to_crs(4326).iloc[0])
        else:
            g = par.loc[[r.feature_id]].geometry if r.feature_id in par.index else None
            geoms.append(None if g is None else g.iloc[0])
    out = gpd.GeoDataFrame(iss.drop(columns="geometry_wkt"), geometry=geoms, crs=4326)
    out = out[out.geometry.notna()]
    p = DATA / "issues.geojson"; out.to_file(p, driver="GeoJSON"); return p, out

def text(res):
    return "\n".join(getattr(c, "text", "") for c in res.content)

def rg(s, cmd, **params):
    r = s.call_tool("run_command", {"command": cmd, "params": params})
    log("rustgis." + cmd, params=params, error=r.is_error, result=text(r)[:300]); return r

def snapshot(s, name):
    r = s.call_tool("view_map", {"width": 1200, "height": 800})
    for c in r.content:
        if c.type == "image":
            p = SNAP / f"{name}.png"; p.write_bytes(base64.b64decode(c.data)); log("snapshot", path=str(p)); return p
    log("snapshot", error=True, result=text(r))

def bbox_of(gdf, ids, pad=0.0015):
    b = gdf[gdf.PARCEL_ID.isin(ids)].total_bounds
    return [b[0]-pad, b[1]-pad, b[2]+pad, b[3]+pad]

def main():
    SNAP.mkdir(parents=True, exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    parcels, n = build_subset(); log("subset", path=str(parcels), features=n)
    ipath, iss = issues_layer(parcels); log("issues_layer", path=str(ipath), n=len(iss))
    pg = gpd.read_file(parcels)
    gis = StdioClient("rustgis-cli", ["mcp", "--data", str(parcels), "--yes"], cwd=str(ROOT))
    gis.initialize()
    try:
        log("tools", rustgis=[t.name for t in gis.list_tools()])

        # (1) GeoRescue inspect
        res = qs.inspect_dataset(path=str(parcels), config_path=CFG,
                                 check=["geometry_invalid", "overlap"], include_wkt=True, limit=20)
        log("georescue.inspect_dataset", summary=res["summary"].get("issues_by_check"), matched=res["matched"])
        geom_issues = [{k: v for k, v in i.items() if k != "geometry_wkt"} for i in res["issues"]]
        log("inspect.findings", geom_issues=geom_issues[:6])

        # (2) RustGIS: issues layer, zoom, snapshots
        rg(gis, "layer.addData", path=str(ipath), name="issues")
        rg(gis, "layer.symbology", layer="issues", type="unique", field="check")
        rg(gis, "layer.outline", layer="issues", color="#FF0000", width=3)
        r = gis.call_tool("list_layers", {}); log("rustgis.list_layers", result=text(r)[:300])
        r = gis.call_tool("read_features", {"layer": "issues", "where": "check = 'overlap'", "limit": 5})
        log("rustgis.read_features", result=text(r)[:400])
        rg(gis, "layer.zoomTo", layer="demo_parcels"); snapshot(gis, "00_overview")
        rg(gis, "select.byAttributes", layer="demo_parcels", where="PARCEL_ID = '04384-000'")
        rg(gis, "map.zoomToExtent", extent=bbox_of(pg, TARGETS["invalid"]))
        snapshot(gis, "01_invalid_04384-000_before")
        rg(gis, "select.byAttributes", layer="demo_parcels", where="PARCEL_ID IN ('02305-005','02272-052')")
        rg(gis, "map.zoomToExtent", extent=bbox_of(pg, TARGETS["overlap"], 0.0006))
        snapshot(gis, "02_overlap_02305-005_02272-052_before")

        # (3) proposed fix -> GeoRescue repair
        log("repair.proposal", fix="04384-000: make_valid (Ring Self-intersection); 02305-005/02272-052: trim 55 sqft overlap from the smaller parcel (max 100 sqft per config)")
        rep = qs.repair_dataset(path=str(parcels), out_dir=str(OUT), config_path=CFG)
        log("georescue.repair_dataset", outputs=rep.get("outputs"))
        with open(OUT / "changelog.csv") as f:
            entries = [row for row in csv.DictReader(f) if row["feature_id"] in sum(TARGETS.values(), [])]
        for e in entries:
            log("changelog", **{k: e[k] for k in ("feature_id", "check", "action", "post_valid", "applied", "before_area", "after_area")})

        # verify in RustGIS
        corr = OUT / "corrected.gpkg"
        rg(gis, "layer.addData", path=str(corr), name="corrected")
        rg(gis, "layer.outline", layer="corrected", color="#00AA00", width=2)
        rg(gis, "select.byAttributes", layer="corrected", where="PARCEL_ID = '04384-000'")
        rg(gis, "map.zoomToExtent", extent=bbox_of(pg, TARGETS["invalid"]))
        snapshot(gis, "03_invalid_04384-000_after")
        # changed parcels as a filled layer, styled by repair action
        ch = pd.read_csv(OUT / "changelog.csv"); ch = ch[ch.applied.astype(str) == "True"]
        ch = ch[ch.action.isin(["make_valid", "trim_overlap"])][["feature_id", "action", "before_area", "after_area"]]
        cg = gpd.read_file(corr); cg = cg[["PARCEL_ID", "geometry"]].merge(ch, left_on="PARCEL_ID", right_on="feature_id")
        cpath = DATA / "changed.geojson"; cg.to_file(cpath, driver="GeoJSON")
        rg(gis, "layer.addData", path=str(cpath), name="changed")
        rg(gis, "layer.symbology", layer="changed", type="unique", field="action")
        rg(gis, "layer.outline", layer="changed", color="#000000", width=2)
        rg(gis, "map.zoomToExtent", extent=bbox_of(pg, TARGETS["overlap"], 0.0006))
        snapshot(gis, "04_overlap_02305-005_02272-052_after")
        rg(gis, "map.zoomToExtent", extent=bbox_of(pg, TARGETS["invalid"]))
        snapshot(gis, "05_invalid_04384-000_after_filled")
        r = gis.call_tool("read_features", {"layer": "changed", "limit": 10})
        log("rustgis.read_features.changed", result=text(r)[:600])
        r = gis.call_tool("run_tool", {"tool": "calculateGeometry", "params": {"input": "corrected"}})
        log("rustgis.run_tool.calculateGeometry", error=r.is_error, result=text(r)[:300])
    finally:
        gis.close()
    (D / "run_log.json").write_text(json.dumps(LOG, indent=1, default=str))

if __name__ == "__main__":
    main()
