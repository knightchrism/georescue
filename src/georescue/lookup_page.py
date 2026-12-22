"""Results lookups page: render recorded query examples from examples/lookup_sessions.json."""
import html
import json
from pathlib import Path

E = html.escape
WIN = r"C:\dev\georescue"  # keep repos under C:\dev, outside OneDrive


def body(path="examples/lookup_sessions.json"):
    p = Path(path)
    if not p.exists():
        return "<h2>Results lookups</h2><p>No recorded lookups yet (run <code>scripts/lookup_demo.py</code>).</p>"
    d = json.loads(p.read_text())
    out = ["<h2>Results lookups</h2><div class='card disc'><b>These are recorded query examples against the redacted results store.</b> "
           "The outputs below are the real responses from the owner-name-redacted DuckDB store, and each answer is filled "
           "in by a fixed template from those outputs. All results are automated, experimental data quality "
           f"test results — proposals, not findings. Recorded {E(d.get('generated', ''))}.</div>",
           "<p><small>Lookups: " + " · ".join(f"<code>{E(t)}</code>" for t in d.get("tools", [])) + "</small></p>"]
    for i, s in enumerate(d["sessions"], 1):
        calls = "".join(
            f"<details><summary><code>{E(c['tool'])}</code> {'✓' if c['ok'] else '✗ refused'}</summary>"
            f"<p><small>arguments</small></p><pre>{E(json.dumps(c['args'], indent=1))}</pre>"
            f"<p><small>output</small></p><pre>{E(json.dumps(c['output'], indent=1, default=str)[:5000])}</pre></details>" for c in s["calls"])
        out.append(f"<div class=card><div class=eyebrow>Lookup {i} · recorded</div><h3>Q: {E(s['question'])}</h3>{calls}"
                   f"<p><b>Answer (template from query outputs):</b> {E(s['answer'])}</p></div>")
    out.append(f"""<h2 id=run>Run it yourself</h2><div class=card><ol>
<li>Install <a href="https://docs.astral.sh/uv/">uv</a> and clone the repo, e.g. to <code>{E(WIN)}</code>.</li>
<li>In that folder: <code>uv sync --extra verify</code>, then <code>uv run georescue run -c configs/duval_fl_ci.yaml</code> (fetches public COJ parcels; it also builds <code>out/georescue.duckdb</code>) or, if you already have <code>out/latest</code>, just <code>uv run georescue load-db</code>.</li>
<li>Query the redacted store with DuckDB, for example <code>uv run python -c "import duckdb; print(duckdb.connect('out/georescue.duckdb', read_only=True).execute('select count(*) from issues').fetchone())"</code>.</li>
<li>Ask the same kinds of questions shown above, e.g. “Why is parcel 001542 0010 flagged?” or “What does sliver_polygon mean?”.</li></ol>
<p><small>The store is read-only (SELECT-only guard, row cap, timeout) and owner names are redacted by default. Repair writes a repaired copy into a new folder only. Results are test results, not surveys or legal advice. Query-guard pattern adapted from the author's <a href="https://github.com/knightchrism/census-pipeline">census-pipeline</a> (MIT).</small></p></div>""")
    return "".join(out)
