"""Share a project: a one-page showcase of what your QoreBit team built, with everyone's faces.

It's a single HTML file with nothing to load from elsewhere, so it can be opened, sent or
published with the website. What you asked for is only on it if you choose so.
"""

import html
import json
import time
from collections import Counter
from pathlib import Path

from .paths import UI


def build(project: str, team: dict, records: list[dict], site_url: str = "", repo_url: str = "",
          include_requests: bool = False) -> str:
    name = Path(project).name or "My project"
    jobs = [r for r in records if r.get("kind") == "job" and r.get("project") == project]
    tasks = [r for r in records if r.get("kind") == "task" and r.get("project") == project and r.get("ok")]
    by_agent = Counter(r.get("agent") for r in jobs if r.get("ok"))
    people = {e["name"]: e for e in team.get("employees", [])}
    crew = [{"nickname": people[a]["nickname"], "title": people[a]["title"], "look": people[a]["look"],
             "name": a, "jobs": n} for a, n in by_agent.most_common() if a in people]
    boss = team.get("manager") or {}
    boss = {"nickname": boss.get("nickname", "Atlas"), "title": boss.get("title", "Manager"),
            "look": boss.get("look", {}), "name": "manager", "jobs": len(tasks)}
    first = min([r["t"] for r in jobs + tasks] or [time.time()])
    days = max(1, round((time.time() - first) / 86400))
    asks = [" ".join(r.get("text", "").split())[:140] for r in tasks[-6:]][::-1] if include_requests else []
    data = json.dumps({"crew": [boss] + crew}).replace("</", "<\\/")
    faces = (UI / "faces.js").read_text(encoding="utf-8").replace("</script", "<\\/script")
    e = html.escape
    links = "".join(f'<a href="{e(u)}">{t}</a>' for u, t in ((site_url, "Visit the site"), (repo_url, "See the code"))
                    if u.startswith("https://"))
    asked = "".join(f"<li>{e(a)}</li>" for a in asks)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(name)} · built with QoreBit</title>
<style>
  :root {{ --gold: #c8b48a; --text: #d9d6cf; --muted: #8d8a84; --line: rgba(255,255,255,.09); }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: radial-gradient(1200px 600px at 50% -10%, #1d1a14, #0b0b0c 60%); color: var(--text);
         font: 15px/1.6 "Segoe UI", system-ui, sans-serif; min-height: 100vh; }}
  main {{ max-width: 920px; margin: 0 auto; padding: 72px 24px; }}
  .eyebrow {{ letter-spacing: .28em; text-transform: uppercase; font-size: 11px; color: var(--gold); }}
  h1 {{ font: 400 clamp(40px, 7vw, 68px)/1.05 Georgia, "Times New Roman", serif; margin: 12px 0 10px; color: #f2efe8; }}
  h1 em {{ color: var(--gold); }}
  .sub {{ color: var(--muted); max-width: 620px; }}
  .stats {{ display: flex; gap: 36px; margin: 34px 0; flex-wrap: wrap; }}
  .stats b {{ display: block; font: 400 38px Georgia, serif; color: #f2efe8; }}
  .stats span {{ font-size: 12px; color: var(--muted); letter-spacing: .08em; text-transform: uppercase; }}
  .crew {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 14px; margin-top: 18px; }}
  .p {{ border: 1px solid var(--line); border-radius: 4px; padding: 20px 14px; text-align: center; background: rgba(255,255,255,.02); }}
  .p .av {{ display: flex; justify-content: center; margin-bottom: 10px; }}
  .p .av svg {{ width: 92px; height: 92px; }}
  .p b {{ display: block; font: 400 21px Georgia, serif; color: #f2efe8; }}
  .p span {{ font-size: 12px; color: var(--muted); }}
  .links {{ display: flex; gap: 12px; margin-top: 26px; flex-wrap: wrap; }}
  .links a {{ color: #0b0b0c; background: var(--gold); padding: 10px 18px; border-radius: 3px; text-decoration: none;
             font-size: 12px; letter-spacing: .14em; text-transform: uppercase; }}
  .links a + a {{ background: transparent; color: var(--gold); border: 1px solid var(--gold); }}
  ul {{ color: var(--muted); padding-left: 18px; }}
  footer {{ margin-top: 60px; font-size: 12px; color: var(--muted); border-top: 1px solid var(--line); padding-top: 16px; }}
  footer b {{ color: var(--gold); font-weight: 500; }}
</style></head><body><main>
<div class="eyebrow">A QoreBit project</div>
<h1>{e(name)}<em>.</em></h1>
<p class="sub">Built by an AI team: {e(boss["nickname"])}, the manager, handed each part to the teammate best suited for it.</p>
{f'<div class="links">{links}</div>' if links else ""}
<div class="stats"><div><b>{len(tasks)}</b><span>Tasks finished</span></div><div><b>{sum(by_agent.values())}</b><span>Jobs done</span></div>
<div><b>{len(crew) + 1}</b><span>Teammates</span></div><div><b>{days}</b><span>Day{"s" if days != 1 else ""}</span></div></div>
<div class="eyebrow">The team</div>
<div class="crew" id="crew"></div>
{f'<div class="eyebrow" style="margin-top:40px">Recent requests</div><ul>{asked}</ul>' if asked else ""}
<footer>Made with <b>QoreBit</b> · By Noctera</footer>
</main>
<script>{faces}</script>
<script>
const DATA = {data};
const esc = s => String(s).replace(/[&<>"]/g, c => ({{"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}})[c]);
document.getElementById("crew").innerHTML = DATA.crew.map(p => `<div class="p"><div class="av">${{face(p.look, "happy")}}</div>
  <b>${{esc(p.nickname)}}</b><span>${{esc(p.title)}}${{p.jobs ? ` · ${{p.jobs}} ${{p.name === "manager" ? "task" : "job"}}${{p.jobs === 1 ? "" : "s"}}` : ""}}</span></div>`).join("");
</script></body></html>"""
