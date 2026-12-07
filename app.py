"""Web demo: streamlit run app.py

The agent prepares everything (scores, forecasts, drafts, brief, tracker).
Sending stays a human decision: each draft has its own approve button.
"""
import os
from pathlib import Path

import streamlit as st

from agent import tools as T
from agent.agent import Agent

st.set_page_config(page_title="TikTok Shop Seeding Agent", layout="wide")
st.title("TikTok Shop Creator Seeding Agent")
st.caption("Demo with fictional creators and public brand information. Sending is simulated (outbox folder).")

with st.sidebar:
    top_n = st.slider("Creators to contact", 1, 6, 3)
    has_key = bool(os.getenv("ANTHROPIC_API_KEY"))
    mode = st.radio("Mode", ["Live (Claude)", "Demo (no API key)"], index=0 if has_key else 1,
                    disabled=not has_key)
    run = st.button("Run seeding round", type="primary")

if run:
    state = T.new_run(Path(__file__).parent / "outputs")
    agent = Agent(state, approve=lambda h, d: False, top_n=top_n)  # approvals happen below, per draft
    with st.spinner("Agent is working..."):
        summary = agent.run_live() if mode.startswith("Live") else agent.run_demo()
    st.session_state.update(state=state, summary=summary)

state: T.RunState | None = st.session_state.get("state")
if not state:
    st.info("Press **Run seeding round** in the sidebar.")
    st.stop()

st.subheader("Agent summary")
st.text(st.session_state["summary"])

tab1, tab2, tab3, tab4, tab5 = st.tabs(["Creators", "Forecast", "Outreach drafts", "Content brief", "Run log"])

with tab1:
    ranked = sorted(state.scores.values(), key=lambda s: -s["score"])
    st.dataframe([{
        "Handle": s["handle"], "Tier": s["tier"], "Followers": s["followers"],
        "Median views": s["median_views"], "Engagement": f"{s['engagement_rate']:.1%}",
        "Score": s["score"], "Picked": "yes" if s["handle"] in state.drafts else "",
        "Notes": "; ".join(s["notes"]),
    } for s in ranked], width="stretch", hide_index=True)

with tab2:
    rows = [{"Handle": f["handle"], "Scenario": sc, "Views": f[sc]["views"], "Orders": f[sc]["orders"],
             "GMV ($)": f[sc]["gmv_usd"], "Cost ($)": f[sc]["cost_usd"], "ROAS": f[sc]["roas"]}
            for f in state.forecasts.values() for sc in ("low", "base", "high")]
    st.dataframe(rows, width="stretch", hide_index=True)
    st.bar_chart({f["handle"]: f["base"]["gmv_usd"] for f in state.forecasts.values()}, y_label="Base-case GMV ($)")

with tab3:
    for handle, drafts in state.drafts.items():
        path = state.out_dir / "drafts" / drafts[-1]["path"]
        with st.expander(f"{handle} - {drafts[-1]['offer_type']}", expanded=False):
            st.markdown(path.read_text(encoding="utf-8"))
            if handle in state.sent:
                st.success("Sent (demo outbox)")
            elif st.button("Approve and send (demo)", key=f"send_{handle}"):
                T.mock_send(state, handle)
                T.write_tracker(state)
                st.rerun()

with tab4:
    brief = state.out_dir / "content_brief.md"
    if brief.exists():
        st.markdown(brief.read_text(encoding="utf-8"))
        st.download_button("Download brief (.md)", brief.read_bytes(), file_name="content_brief.md")

with tab5:
    st.code("\n".join(state.log))
    tracker = state.out_dir / "creator_tracker.xlsx"
    if tracker.exists():
        st.download_button("Download tracker (.xlsx)", tracker.read_bytes(), file_name="creator_tracker.xlsx")
