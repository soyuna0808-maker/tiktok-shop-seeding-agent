"""Deterministic tools the agent can call.

Numbers (scores, forecasts) are always computed here in code, never by the LLM.
The LLM decides *what* to do and writes the English copy; these functions do the math,
the compliance checks, and the file outputs.
"""
from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


# ---------------------------------------------------------------- data
def load_brand(path: Path = DATA / "brand.json") -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_creators(path: Path = DATA / "creators_sample.csv") -> list[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for k in ("followers", "median_views", "avg_likes", "avg_comments", "avg_shares", "shop_videos_90d"):
                r[k] = int(r[k])
            for k in ("lip_beauty_share", "us_audience_share"):
                r[k] = float(r[k])
            r["kbeauty_content"] = r["kbeauty_content"].strip().lower() == "yes"
            rows.append(r)
    return rows


def tier(followers: int) -> str:
    if followers < 10_000:
        return "Nano"
    if followers < 100_000:
        return "Micro"
    if followers < 500_000:
        return "Mid"
    if followers < 1_000_000:
        return "Macro"
    return "Mega"


# ---------------------------------------------------------------- scoring (100 points)
def score_creator(c: dict) -> dict:
    """Fit 30 + view health 20 + engagement 20 + commerce 20 + brand safety 10."""
    fit = 20 * min(c["lip_beauty_share"] / 0.8, 1) + (10 if c["kbeauty_content"] else 0)

    view_ratio = c["median_views"] / max(c["followers"], 1)        # healthy if >= 0.4
    health = 20 * min(view_ratio / 0.4, 1)

    eng_rate = (c["avg_likes"] + c["avg_comments"] + c["avg_shares"]) / max(c["median_views"], 1)
    engagement = 20 * min(eng_rate / 0.10, 1)                       # 10%+ = full marks

    commerce = 20 * min(c["shop_videos_90d"] / 20, 1)               # 20+ shoppable videos in 90 days
    safety = 10 if c["brand_safety"] == "ok" else 0

    total = fit + health + engagement + commerce + safety
    notes = []
    if c["us_audience_share"] < 0.6:
        notes.append(f"US audience only {c['us_audience_share']:.0%}")
    if c["competitor_collab"]:
        notes.append(f"recent collab with {c['competitor_collab']}")
    if c["brand_safety"] != "ok":
        notes.append("brand-safety flag: review content before contact")
    if view_ratio < 0.2:
        notes.append("low views vs followers (possible inactive audience)")

    return {
        "handle": c["handle"],
        "tier": tier(c["followers"]),
        "followers": c["followers"],
        "median_views": c["median_views"],
        "engagement_rate": round(eng_rate, 4),
        "score": round(total, 1),
        "breakdown": {
            "fit": round(fit, 1), "view_health": round(health, 1),
            "engagement": round(engagement, 1), "commerce": round(commerce, 1), "safety": safety,
        },
        "notes": notes,
        "contact": c["contact"],
        "recent_video": c["recent_video"],
    }


# ---------------------------------------------------------------- forecast
def forecast(c: dict, brand: dict) -> dict:
    a, o = brand["forecast_assumptions"], brand["offer"]
    t = tier(c["followers"])
    fixed_cost = o["seed_units"] * o["unit_cost_usd"] + o["shipping_usd"] + o["flat_fee_by_tier"].get(t, 0)
    out = {"handle": c["handle"], "tier": t, "fixed_cost_usd": fixed_cost}
    for s in ("low", "base", "high"):
        views = c["median_views"] * a["sponsored_view_factor"][s]
        clicks = views * a["ctr"][s]
        orders = clicks * a["cvr"][s]
        gmv = orders * a["aov_usd"]
        cost = fixed_cost + gmv * o["commission_rate"]
        out[s] = {
            "views": round(views), "clicks": round(clicks), "orders": round(orders, 1),
            "gmv_usd": round(gmv, 2), "cost_usd": round(cost, 2),
            "roas": round(gmv / cost, 2) if cost else None,
        }
    # views needed for GMV to cover cost (base scenario)
    per_view_gmv = a["ctr"]["base"] * a["cvr"]["base"] * a["aov_usd"]
    margin_per_view = per_view_gmv * (1 - o["commission_rate"])
    out["breakeven_views_base"] = round(fixed_cost / margin_per_view) if margin_per_view else None
    return out


# ---------------------------------------------------------------- compliance
def check_claims(text: str, brand: dict) -> dict:
    hits = []
    # Words inside quotes are instructions about wording (e.g. 'No "heals"'), not claims.
    low = re.sub(r"[\"“][^\"”]*[\"”]", "", text.lower())
    for p in brand["banned_phrases"]:
        if p == "%":
            # Percentages are allowed only for the commission offer ("20% commission").
            rest = re.sub(r"\d+(\.\d+)?\s*%\s*(affiliate\s+)?commission", "", low)
            if re.search(r"\d+(\.\d+)?\s*%", rest):
                hits.append("unapproved percentage")
        elif re.search(rf"\b{re.escape(p)}\b", low):
            hits.append(p)
    has_disclosure = any(k in low for k in ("#ad", "disclos", "#partner"))
    return {"ok": not hits, "banned_found": sorted(set(hits)), "mentions_disclosure": has_disclosure}


# ---------------------------------------------------------------- run state + outputs
@dataclass
class RunState:
    out_dir: Path
    brand: dict
    creators: dict[str, dict]
    scores: dict[str, dict] = field(default_factory=dict)
    forecasts: dict[str, dict] = field(default_factory=dict)
    drafts: dict[str, list[dict]] = field(default_factory=dict)
    sent: list[str] = field(default_factory=list)
    log: list[str] = field(default_factory=list)

    def note(self, line: str) -> None:
        self.log.append(line)
        print(line)


def new_run(out_root: Path) -> RunState:
    out = Path(out_root) / datetime.now().strftime("run_%Y%m%d_%H%M%S")
    (out / "drafts").mkdir(parents=True, exist_ok=True)
    (out / "outbox").mkdir(exist_ok=True)
    creators = {c["handle"]: c for c in load_creators()}
    return RunState(out_dir=out, brand=load_brand(), creators=creators)


def save_draft(st: RunState, handle: str, offer_type: str, channel: str, subject: str, body: str) -> dict:
    check = check_claims(body, st.brand)
    if not check["ok"]:
        return {"saved": False, "reason": "claims check failed", **check}
    slug = handle.strip("@").replace(".", "_")
    path = st.out_dir / "drafts" / f"{slug}_{offer_type}_{channel}.md"
    head = f"# {handle} | {offer_type} | {channel}\n\n" + (f"**Subject:** {subject}\n\n" if subject else "")
    path.write_text(head + body.strip() + "\n", encoding="utf-8")
    st.drafts.setdefault(handle, []).append({"offer_type": offer_type, "channel": channel, "path": path.name})
    return {"saved": True, "file": str(path.relative_to(st.out_dir)), **check}


def save_brief(st: RunState, markdown: str) -> dict:
    check = check_claims(markdown, st.brand)
    if not check["ok"]:
        return {"saved": False, "reason": "claims check failed", **check}
    path = st.out_dir / "content_brief.md"
    path.write_text(markdown.strip() + "\n", encoding="utf-8")
    return {"saved": True, "file": path.name, **check}


def mock_send(st: RunState, handle: str) -> dict:
    """Demo only: copies the draft to outbox/ instead of sending a real email."""
    drafts = st.drafts.get(handle)
    if not drafts:
        return {"sent": False, "reason": "no draft saved for this creator"}
    src = st.out_dir / "drafts" / drafts[-1]["path"]
    (st.out_dir / "outbox" / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    st.sent.append(handle)
    return {"sent": True, "outbox_file": f"outbox/{src.name}"}


def write_tracker(st: RunState) -> dict:
    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="C0392B")

    def sheet(ws, headers, rows):
        ws.append(headers)
        for cell in ws[1]:
            cell.font, cell.fill = head_font, head_fill
        for r in rows:
            ws.append(r)
        for i, h in enumerate(headers, 1):
            width = max(len(str(h)), *(len(str(r[i - 1])) for r in rows)) if rows else len(h)
            ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 48)
        ws.freeze_panes = "A2"

    ranked = sorted(st.scores.values(), key=lambda s: -s["score"])
    sheet(wb.active, [
        "Handle", "Tier", "Followers", "Median views", "Engagement rate", "Score",
        "Fit", "View health", "Engagement", "Commerce", "Safety", "Notes", "Contact",
        "Draft saved", "Status", "Reply", "Post date", "Actual views", "Actual orders", "Actual GMV ($)",
    ], [[
        s["handle"], s["tier"], s["followers"], s["median_views"], s["engagement_rate"], s["score"],
        *s["breakdown"].values(), "; ".join(s["notes"]), s["contact"],
        "yes" if s["handle"] in st.drafts else "",
        "Sent (demo)" if s["handle"] in st.sent else ("Draft ready" if s["handle"] in st.drafts else "Not contacted"),
        "", "", "", "", "",
    ] for s in ranked])
    wb.active.title = "Creators"

    fc_rows = []
    for f in st.forecasts.values():
        for s in ("low", "base", "high"):
            d = f[s]
            fc_rows.append([f["handle"], f["tier"], s, d["views"], d["clicks"], d["orders"],
                            d["gmv_usd"], d["cost_usd"], d["roas"], f["breakeven_views_base"]])
    sheet(wb.create_sheet("Forecast"), [
        "Handle", "Tier", "Scenario", "Views", "Clicks", "Orders", "GMV ($)", "Cost ($)", "ROAS",
        "Break-even views (base)",
    ], fc_rows)

    a = st.brand["forecast_assumptions"]
    sheet(wb.create_sheet("Assumptions"), ["Assumption", "Low", "Base", "High"], [
        ["Sponsored view factor", *a["sponsored_view_factor"].values()],
        ["CTR (views to clicks)", *a["ctr"].values()],
        ["CVR (clicks to orders)", *a["cvr"].values()],
        ["AOV ($)", a["aov_usd"], a["aov_usd"], a["aov_usd"]],
        ["Commission rate", *[st.brand["offer"]["commission_rate"]] * 3],
    ])
    path = st.out_dir / "creator_tracker.xlsx"
    wb.save(path)
    return {"file": path.name, "creators": len(ranked), "forecast_rows": len(fc_rows)}
