"""The agent: Claude plans and writes, tools compute and save.

Two modes:
- live: Claude (Anthropic API) runs a tool-use loop and decides each step.
- demo: a scripted planner calls the same tools in the same order with template copy,
        so the whole pipeline can be shown without an API key.
"""
from __future__ import annotations

import json
import os
from typing import Callable

from . import tools as T
from .templates import demo_brief, demo_outreach

SYSTEM_PROMPT = """You are a TikTok Shop creator-seeding agent for a Korean beauty brand selling in North America.
You do the job of a marketing intern, end to end:
1. Read the brand profile.
2. Score all candidate creators and pick the top {top_n} who are a good fit (respect notes such as brand-safety flags).
3. Forecast views, orders and GMV for each pick. Never invent numbers: use the forecast tool.
4. For each pick, write one personalized English outreach message (email) that names something specific from
   their recent video, explains deliverables, compensation (free product + commission, plus flat fee if the
   offer has one for their tier) and the disclosure requirement (#ad + TikTok commercial content setting).
   Choose offer_type: "gifting" (no posting obligation), "seeding_commission" or "paid" (flat fee + commission).
   Save it with save_outreach_draft. If the claims check fails, rewrite and save again.
5. Write ONE English content brief (markdown) for the campaign: overview, product and approved claims only,
   brand vibe, 3-5 hook ideas, formats, must-haves and don'ts, deliverables, disclosure, compensation.
   Save it with save_content_brief.
6. Call update_tracker.
7. Ask for send approval with request_send_approval for each pick. Never claim a message was sent unless the
   tool says sent=true.
Rules: use only the brand's approved_claims for product benefits; no medical claims; no percentages other than
the commission rate. Keep messages under 180 words. Finish with a short summary for the marketing manager:
who you picked and why, base-case GMV per creator, and what needs a human decision."""

TOOL_SPECS = [
    {"name": "get_brand_profile", "description": "Brand, product, approved claims, offer terms and forecast assumptions.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "score_creators", "description": "Score every candidate creator (100 points) and return them ranked.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "forecast_performance", "description": "Low/base/high forecast of views, orders, GMV, cost and ROAS.",
     "input_schema": {"type": "object", "properties": {"handle": {"type": "string"}}, "required": ["handle"]}},
    {"name": "save_outreach_draft", "description": "Run the claims check and save an outreach draft. Does NOT send.",
     "input_schema": {"type": "object", "properties": {
         "handle": {"type": "string"},
         "offer_type": {"type": "string", "enum": ["gifting", "seeding_commission", "paid"]},
         "channel": {"type": "string", "enum": ["email", "dm"]},
         "subject": {"type": "string"}, "body": {"type": "string"}},
         "required": ["handle", "offer_type", "channel", "body"]}},
    {"name": "save_content_brief", "description": "Run the claims check and save the campaign content brief (markdown).",
     "input_schema": {"type": "object", "properties": {"markdown": {"type": "string"}}, "required": ["markdown"]}},
    {"name": "update_tracker", "description": "Write the creator tracker spreadsheet (scores, forecasts, status).",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "request_send_approval", "description": "Ask the human manager to approve sending the saved draft.",
     "input_schema": {"type": "object", "properties": {"handle": {"type": "string"}}, "required": ["handle"]}},
]


class Agent:
    def __init__(self, state: T.RunState, approve: Callable[[str, str], bool], top_n: int = 3):
        self.st, self.approve, self.top_n = state, approve, top_n

    # -------------------------------------------------------- tool dispatch
    def call_tool(self, name: str, args: dict) -> dict:
        st = self.st
        if name == "get_brand_profile":
            return st.brand
        if name == "score_creators":
            st.scores = {h: T.score_creator(c) for h, c in st.creators.items()}
            return {"ranked": sorted(st.scores.values(), key=lambda s: -s["score"])}
        if name == "forecast_performance":
            c = st.creators.get(args["handle"])
            if not c:
                return {"error": f"unknown handle {args['handle']}"}
            st.forecasts[c["handle"]] = T.forecast(c, st.brand)
            return st.forecasts[c["handle"]]
        if name == "save_outreach_draft":
            return T.save_draft(st, args["handle"], args["offer_type"], args["channel"],
                                args.get("subject", ""), args["body"])
        if name == "save_content_brief":
            return T.save_brief(st, args["markdown"])
        if name == "update_tracker":
            return T.write_tracker(st)
        if name == "request_send_approval":
            h = args["handle"]
            drafts = st.drafts.get(h)
            if not drafts:
                return {"approved": False, "reason": "no saved draft"}
            text = (st.out_dir / "drafts" / drafts[-1]["path"]).read_text(encoding="utf-8")
            if self.approve(h, text):
                return {"approved": True, **T.mock_send(st, h)}
            return {"approved": False, "sent": False, "reason": "manager did not approve"}
        return {"error": f"unknown tool {name}"}

    def _run_tool(self, name: str, args: dict) -> dict:
        short = {k: (v[:40] + "...") if isinstance(v, str) and len(v) > 40 else v for k, v in args.items()}
        self.st.note(f"  -> {name}({json.dumps(short, ensure_ascii=False)})")
        result = self.call_tool(name, args)
        if isinstance(result, dict) and ("saved" in result or "sent" in result or "approved" in result):
            self.st.note(f"     {json.dumps(result, ensure_ascii=False)}")
        return result

    # -------------------------------------------------------- live mode (Claude)
    def run_live(self, model: str | None = None, max_turns: int = 40) -> str:
        import anthropic

        client = anthropic.Anthropic()
        model = model or os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
        messages = [{"role": "user", "content": "Run this week's creator seeding round for the brand."}]
        system = SYSTEM_PROMPT.format(top_n=self.top_n)
        for _ in range(max_turns):
            resp = client.messages.create(model=model, max_tokens=4096, system=system,
                                          tools=TOOL_SPECS, messages=messages)
            messages.append({"role": "assistant", "content": resp.content})
            for block in resp.content:
                if block.type == "text" and block.text.strip():
                    self.st.note(f"[agent] {block.text.strip()}")
            if resp.stop_reason != "tool_use":
                return "\n".join(b.text for b in resp.content if b.type == "text")
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    out = self._run_tool(block.name, block.input)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": json.dumps(out, ensure_ascii=False, default=str)})
            messages.append({"role": "user", "content": results})
        return "Stopped: reached the turn limit."

    # -------------------------------------------------------- demo mode (no API key)
    def run_demo(self) -> str:
        st = self.st
        st.note("[agent] Reading brand profile and scoring candidates.")
        brand = self._run_tool("get_brand_profile", {})
        ranked = self._run_tool("score_creators", {})["ranked"]
        picks = [s for s in ranked if "brand-safety flag: review content before contact" not in s["notes"]][: self.top_n]
        st.note("[agent] Picked: " + ", ".join(f"{p['handle']} ({p['score']})" for p in picks))

        for p in picks:
            f = self._run_tool("forecast_performance", {"handle": p["handle"]})
            offer_type = "paid" if brand["offer"]["flat_fee_by_tier"].get(p["tier"], 0) else "seeding_commission"
            subject, body = demo_outreach(st.creators[p["handle"]], p, brand, offer_type)
            self._run_tool("save_outreach_draft", {"handle": p["handle"], "offer_type": offer_type,
                                                   "channel": "email", "subject": subject, "body": body})

        self._run_tool("save_content_brief", {"markdown": demo_brief(brand)})
        self._run_tool("update_tracker", {})
        for p in picks:
            self._run_tool("request_send_approval", {"handle": p["handle"]})

        lines = ["Summary for the marketing manager:"]
        for p in picks:
            b = st.forecasts[p["handle"]]["base"]
            lines.append(f"- {p['handle']} ({p['tier']}, score {p['score']}): base case ~{b['orders']:.0f} orders, "
                         f"${b['gmv_usd']:,.0f} GMV, ROAS {b['roas']}" + (f" | note: {'; '.join(p['notes'])}" if p["notes"] else ""))
        lines.append(f"- Sent: {', '.join(st.sent) or 'none'} (demo: copied to outbox/, no real email).")
        lines.append("- Needs a human decision: final commission rate, flat fees for Mid+ tiers, ship dates.")
        summary = "\n".join(lines)
        st.note(summary)
        return summary
