"""Build demo/implosion.html (standalone, offline) from runs/physics_champions.json.
Refresh data: for each wl, GET /api/champion_detail?wl=<wl>&zoning=score from the cockpit and repack (see SCRIPT.md)."""
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
tpl = (ROOT / "demo/implosion_template.html").read_text()
data = (ROOT / "runs/physics_champions.json").read_text().replace("</", "<\\/")
(ROOT / "demo/implosion.html").write_text(tpl.replace("__DATA__", data))
print("wrote demo/implosion.html")
