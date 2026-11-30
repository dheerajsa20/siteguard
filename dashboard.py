"""Supervisor dashboard (owner: Shashank).

Run:        streamlit run dashboard.py
Self-test:  python dashboard.py        (prints today's numbers, no browser)

Reads siteguard.db through a READ-ONLY connection opened on every refresh
(main.py is the only writer), and shows the live frame that main.py saves
to config.LIVE_FRAME every second.
"""
import os
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

import config

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
TYPES = ["no_helmet", "no_vest", "zone", "fall"]
LABELS = {"no_helmet": "Missing helmet", "no_vest": "Missing vest", "zone": "Danger zone", "fall": "Fall"}
COLUMNS = ["id", "ts", "camera", "track_id", "type", "snapshot"]
# Chart colours, checked for colour-blind separation and contrast on the navy background
COLOUR_TODAY, COLOUR_YESTERDAY = "#E07E00", "#4FA3E0"
SCORE_COLOURS = {"good": "#3DDC84", "warn": "#EF8600", "bad": "#FF5C5C"}


# ------------------------------------------------------------------ data (no Streamlit here)
def query(sql, args=(), db_path=None):
    """Run one SELECT on a read-only connection. Retries once if the database is busy.
    Returns a DataFrame (empty if the database does not exist yet)."""
    path = db_path or config.DB_PATH
    if not os.path.exists(path):
        return pd.DataFrame()
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    for attempt in (1, 2):
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=2)
            try:
                return pd.read_sql_query(sql, conn, params=list(args))
            finally:
                conn.close()
        except (sqlite3.OperationalError, pd.errors.DatabaseError) as e:
            busy = "locked" in str(e) or "busy" in str(e)
            if busy and attempt == 1:
                time.sleep(0.3)
                continue
            if "no such table" in str(e):                # database created but still empty
                return pd.DataFrame()
            raise
    return pd.DataFrame()


def load_rows(days, camera=None, db_path=None):
    """All violations on the given days ('YYYY-MM-DD' strings), newest first."""
    marks = ",".join("?" * len(days))
    sql = f"SELECT {', '.join(COLUMNS)} FROM violations WHERE substr(ts, 1, 10) IN ({marks})"
    args = list(days)
    if camera:
        sql += " AND camera = ?"
        args.append(camera)
    df = query(sql + " ORDER BY ts DESC, id DESC", args, db_path)
    return df if len(df) else pd.DataFrame(columns=COLUMNS)


def load_cameras(db_path=None):
    df = query("SELECT DISTINCT camera FROM violations ORDER BY camera", (), db_path)
    return [c for c in df["camera"].tolist() if c] if len(df) else []


def counts(df, day):
    """{type: count} for one day, every type present."""
    d = df[df["ts"].astype(str).str.startswith(day)]
    vc = d["type"].value_counts()
    return {t: int(vc.get(t, 0)) for t in TYPES}


def score(c):
    """Safety score from counts: 100 minus penalties, never below 0 (same as db.safety_score)."""
    return max(0, 100 - sum(config.SCORE_PENALTY.get(t, 0) * n for t, n in c.items()))


def score_level(s):
    """'good' (green), 'warn' (orange) or 'bad' (red)."""
    if s >= config.SCORE_GOOD:
        return "good"
    return "warn" if s >= config.SCORE_WARN else "bad"


def hourly(df, day):
    """Violations per hour (0-23) on one day."""
    d = df[df["ts"].astype(str).str.startswith(day)]
    hours = pd.to_datetime(d["ts"], errors="coerce").dt.hour.dropna().astype(int)
    return hours.value_counts().reindex(range(24), fill_value=0)


def readable(df):
    """The violations table with friendly column names and labels."""
    out = pd.DataFrame({
        "Time": df["ts"].astype(str).str[11:19],
        "Camera": df["camera"],
        "Worker": df["track_id"].map(lambda x: f"#{int(x)}" if pd.notna(x) else "?"),
        "Violation": df["type"].map(lambda t: LABELS.get(t, t)),
    })
    return out.reset_index(drop=True)


def resolve(path):
    """Snapshot paths are saved relative to the project folder."""
    if not isinstance(path, str) or not path:
        return None
    for p in (path, os.path.join(PROJECT_DIR, path)):
        if os.path.exists(p):
            return p
    return None


def is_complete_jpeg(data):
    """True if the bytes are a whole JPEG (not a file caught half-written)."""
    return len(data) > 4 and data[:2] == b"\xff\xd8" and data.rstrip(b"\x00")[-2:] == b"\xff\xd9"


def read_live_frame():
    """(jpeg bytes or None, modified time or None)."""
    path = resolve(config.LIVE_FRAME)
    if not path:
        return None, None
    try:
        mtime = os.path.getmtime(path)
        with open(path, "rb") as f:
            data = f.read()
    except OSError:                                       # being replaced right now
        return None, None
    return (data if is_complete_jpeg(data) else None), mtime


# ------------------------------------------------------------------ the page
def score_card(st, value, delta):
    level = score_level(value)
    word = {"good": "Good", "warn": "Needs attention", "bad": "Unsafe"}[level]
    icon = {"good": "✔", "warn": "⚠", "bad": "✖"}[level]
    arrow = "" if delta == 0 else ("▲ +" if delta > 0 else "▼ ")
    delta_text = f"{arrow}{delta} vs yesterday" if delta else "same as yesterday"
    st.markdown(
        f"""<div style="border:2px solid {SCORE_COLOURS[level]};border-radius:10px;padding:14px 16px;
        min-height:134px;box-sizing:border-box;">
        <div style="font-size:0.85rem;opacity:0.85;">Safety score</div>
        <div style="font-size:2.2rem;font-weight:700;color:{SCORE_COLOURS[level]};line-height:1.1;">{value}
        <span style="font-size:0.9rem;font-weight:600;">{icon} {word}</span></div>
        <div style="font-size:0.8rem;opacity:0.85;">{delta_text}</div></div>""",
        unsafe_allow_html=True)


def main():
    import streamlit as st

    st.set_page_config(page_title="SiteGuard Dashboard", page_icon="⛑", layout="wide")

    # ---- sidebar
    st.sidebar.header("Filters")
    try:
        cameras = load_cameras()
        db_error = None
    except Exception as e:  # noqa: BLE001
        cameras, db_error = [], e
    camera_choice = st.sidebar.selectbox("Camera", ["All cameras"] + cameras)
    camera = None if camera_choice == "All cameras" else camera_choice
    day_d = st.sidebar.date_input("Date", value=date.today(), max_value=date.today())
    refresh_options = [0, 2, 5, 10, 30, 60]
    default = refresh_options.index(config.REFRESH_SEC) if config.REFRESH_SEC in refresh_options else 2
    refresh = st.sidebar.selectbox("Refresh every", refresh_options, index=default,
                                   format_func=lambda s: "Off" if s == 0 else f"{s} s")
    if refresh:
        try:
            from streamlit_autorefresh import st_autorefresh
            st_autorefresh(interval=refresh * 1000, key="refresh")
        except ImportError:
            st.sidebar.caption("Install streamlit-autorefresh for automatic refresh.")

    day = day_d.isoformat()
    prev = (day_d - timedelta(days=1)).isoformat()
    is_today = day_d == date.today()

    st.title("SiteGuard – Supervisor Dashboard")
    st.caption(f"{config.SITE_NAME}  ·  {day_d:%A %d %B %Y}"
               + (f"  ·  {camera}" if camera else "  ·  all cameras"))

    try:
        if db_error:
            raise db_error
        df = load_rows([day, prev], camera)
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not read the database ({e}). Showing no data.")
        df = pd.DataFrame(columns=COLUMNS)
    today_df = df[df["ts"].astype(str).str.startswith(day)]
    c_day, c_prev = counts(df, day), counts(df, prev)
    s_day, s_prev = score(c_day), score(c_prev)

    # ---- metric row
    cols = st.columns(6)
    with cols[0]:
        score_card(st, s_day, s_day - s_prev)
    total_day, total_prev = sum(c_day.values()), sum(c_prev.values())
    cols[1].metric("Violations today" if is_today else "Violations", total_day,
                   delta=total_day - total_prev, delta_color="inverse", border=True)
    for col, t, label in zip(cols[2:], TYPES, ["Missing helmet", "Missing vest", "Zone entries", "Falls"]):
        col.metric(label, c_day[t], delta=c_day[t] - c_prev[t], delta_color="inverse", border=True)
    st.caption("Changes are compared with the day before. For violations, red = more than yesterday.")

    # ---- live view + table
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Live view")
        data, mtime = read_live_frame()
        if data is not None:
            st.session_state["live"] = data               # remember the last complete frame
        shown = st.session_state.get("live")
        if shown is not None:
            st.image(shown, width="stretch")
        else:
            st.info("No live view yet. Start main.py to see the camera here.")
        if mtime:
            st.caption(f"Last update {datetime.fromtimestamp(mtime):%H:%M:%S}")
            age = time.time() - mtime
            if age > config.LIVE_STALE_SEC:
                st.warning(f"No new data for {age / 60:.0f} minutes. Is main.py running?")
    with right:
        st.subheader("Recent violations")
        if len(today_df):
            st.dataframe(readable(today_df.head(100)), hide_index=True, height=420)
        else:
            st.info("No violations recorded on this day.")

    # ---- latest snapshots
    st.subheader("Latest snapshots")
    latest = today_df.head(6)
    if not len(latest):
        st.caption("Snapshots of violations will appear here.")
    grid = st.columns(3)
    for i, (_, r) in enumerate(latest.iterrows()):
        cap = f"{LABELS.get(r['type'], r['type'])} · Worker #{r['track_id']} · {r['camera']} · {str(r['ts'])[11:19]}"
        with grid[i % 3]:
            path = resolve(r["snapshot"])
            if path:
                try:
                    st.image(path, caption=cap, width="stretch")
                    continue
                except Exception:  # noqa: BLE001  broken image file
                    pass
            st.warning(f"Image missing  \n{cap}")

    # ---- charts
    a, b = st.columns(2)
    with a:
        st.subheader("Violations by type")
        by_type = pd.DataFrame({"Violations": [c_day[t] for t in TYPES]}, index=[LABELS[t] for t in TYPES])
        # horizontal bars keep the labels readable; in this mode x_label names the category axis
        st.bar_chart(by_type, color=COLOUR_TODAY, horizontal=True, sort=False, x_label="", y_label="Violations",
                     height=300)
    with b:
        st.subheader("Violations per hour")
        name_day = "Today" if is_today else f"{day_d:%d %b}"
        name_prev = "Yesterday" if is_today else f"{day_d - timedelta(days=1):%d %b}"
        per_hour = pd.DataFrame({name_day: hourly(df, day), name_prev: hourly(df, prev)})
        if is_today:                                      # hours that have not happened yet: no line
            per_hour.loc[per_hour.index > datetime.now().hour, name_day] = None
        per_hour.index.name = "Hour"
        st.line_chart(per_hour, color=[COLOUR_TODAY, COLOUR_YESTERDAY], x_label="Hour of day",
                      y_label="Violations")
    with st.expander("Table view of the charts"):
        st.dataframe(per_hour.T, hide_index=False)


def self_test():
    """Print what the dashboard would show, without a browser."""
    day = date.today().isoformat()
    prev = (date.today() - timedelta(days=1)).isoformat()
    df = load_rows([day, prev])
    c = counts(df, day)
    print(f"Database: {config.DB_PATH} ({'found' if os.path.exists(config.DB_PATH) else 'not created yet'})")
    print(f"Cameras: {load_cameras() or 'none'}")
    print(f"Today {day}: {c}, safety score {score(c)} ({score_level(score(c))})")
    print(f"Yesterday {prev}: {counts(df, prev)}, safety score {score(counts(df, prev))}")
    data, mtime = read_live_frame()
    print("Live frame:", "none" if mtime is None else
          f"updated {datetime.fromtimestamp(mtime):%H:%M:%S}, complete JPEG: {data is not None}")
    print("Start the dashboard with:  streamlit run dashboard.py")


def _inside_streamlit():
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx(suppress_warning=True) is not None
    except Exception:  # noqa: BLE001
        return False


if __name__ == "__main__":
    if _inside_streamlit():
        main()
    else:
        self_test()
