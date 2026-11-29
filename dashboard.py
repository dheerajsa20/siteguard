"""Supervisor dashboard (owner: Shashank).

STARTER VERSION: shows the score, counts, live view and recent violations.
Run:  streamlit run dashboard.py
Shashank: build the full layout from the dashboard cards on the build board.
"""
import os
import sqlite3
from datetime import date

import pandas as pd
import streamlit as st

import config

st.set_page_config(page_title="SiteGuard Dashboard", layout="wide")
try:
    from streamlit_autorefresh import st_autorefresh
    st_autorefresh(interval=5000, key="refresh")
except ImportError:
    st.caption("Install streamlit-autorefresh for automatic refresh.")

st.title("SiteGuard – Supervisor Dashboard")


def load():
    if not os.path.exists(config.DB_PATH):
        return pd.DataFrame(columns=["id", "ts", "camera", "track_id", "type", "snapshot"])
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    try:
        return pd.read_sql("SELECT * FROM violations ORDER BY id DESC", conn)
    finally:
        conn.close()


df = load()
today = df[df["ts"].astype(str).str.startswith(date.today().isoformat())] if len(df) else df
counts = today["type"].value_counts().to_dict() if len(today) else {}
score = max(0, 100 - sum(config.SCORE_PENALTY.get(t, 0) * n for t, n in counts.items()))

c = st.columns(6)
c[0].metric("Safety score", score)
c[1].metric("Violations today", len(today))
c[2].metric("Missing helmet", counts.get("no_helmet", 0))
c[3].metric("Missing vest", counts.get("no_vest", 0))
c[4].metric("Zone entries", counts.get("zone", 0))
c[5].metric("Falls", counts.get("fall", 0))

left, right = st.columns([3, 2])
with left:
    st.subheader("Live view")
    if os.path.exists(config.LIVE_FRAME):
        try:
            st.image(config.LIVE_FRAME, use_container_width=True)
        except Exception:  # noqa: BLE001  file being replaced right now
            st.info("Updating…")
    else:
        st.info("Start main.py to see the live view.")
with right:
    st.subheader("Recent violations")
    st.dataframe(df[["ts", "camera", "track_id", "type"]].head(50), hide_index=True, use_container_width=True)

st.subheader("Latest snapshots")
cols = st.columns(3)
for i, (_, r) in enumerate(df.head(6).iterrows()):
    if isinstance(r["snapshot"], str) and os.path.exists(r["snapshot"]):
        cols[i % 3].image(r["snapshot"], caption=f"{r['type']} · ID {r['track_id']} · {r['ts']}")
