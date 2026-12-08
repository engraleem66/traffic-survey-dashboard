import io
import json
import urllib.request

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from traffic import DEFAULTS, STEP, calculate, example, normalize

NAVY = "#122a46"
TEAL = "#087f80"
PALETTE = [TEAL, "#244d73", "#e6a243", "#7ba9bd", "#6573a1"]


def plot(fig, height=340):
    fig.update_layout(
        template="plotly_white", height=height, margin=dict(l=12, r=18, t=30, b=12),
        font=dict(color=NAVY), paper_bgcolor="white", plot_bgcolor="white",
    )
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False})


def tick_label(value):
    return value.strftime("%H:%M")


def groq_summary(key, metrics):
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": "Summarize the supplied traffic statistics in two sentences. "
             "Use only the given facts. The PCUs correspond to the vehicle-volume peak hour."},
            {"role": "user", "content": json.dumps(metrics)},
        ],
    }
    request = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(payload).encode(), headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)["choices"][0]["message"]["content"]


def main():
    st.set_page_config(page_title="Traffic Survey Dashboard", page_icon="🚦", layout="wide")
    st.markdown("""<style>
        .stApp, [data-testid="stHeader"] {background:#f7fafc}
        [data-testid="stSidebar"] {background:#edf4f7}
        h1,h2,h3,[data-testid="stMetricValue"] {color:#122a46}
        [data-testid="stMetric"] {background:white;border:1px solid #e0ebf0;
          border-top:3px solid #087f80;border-radius:10px;padding:16px}
        .block-container {padding-top:2.6rem}
        </style>""", unsafe_allow_html=True)
    st.title("Traffic Survey Dashboard")
    st.caption("Classified traffic counts · One survey day · 15-minute intervals")
    sample = example()
    with st.sidebar:
        st.header("Survey data")
        upload = st.file_uploader("Upload CSV or Excel", type=["csv", "xlsx", "xls"])
        st.download_button("Download example CSV", sample.to_csv(index=False), "example-traffic.csv", "text/csv")
        st.caption("Required columns: interval_start, direction, vehicle_class, count. Include a zero row when a class was observed but no vehicles passed.")
        try:
            raw = sample
            if upload is not None:
                stream = io.BytesIO(upload.getvalue())
                if upload.name.lower().endswith(".csv"):
                    raw = pd.read_csv(stream, encoding="utf-8-sig")
                else:
                    with pd.ExcelFile(stream) as workbook:
                        sheet = st.selectbox("Worksheet", workbook.sheet_names)
                        raw = workbook.parse(sheet)
            frame = normalize(raw)
        except Exception as exc:
            st.error(f"Could not read the survey. {exc}")
            return

        st.header("Filters")
        direction_options = sorted(frame.direction.unique())
        class_options = sorted(frame.vehicle_class.unique())
        directions = st.multiselect("Directions", direction_options, default=direction_options)
        classes = st.multiselect("Vehicle classes", class_options, default=class_options)
        day = frame.interval_start.min().normalize()
        slots = pd.date_range(day, periods=96, freq=STEP).tolist()
        start, end = st.select_slider("Expected interval starts", slots,
            value=(frame.interval_start.min(), frame.interval_start.max()), format_func=tick_label)

        factors = {}
        known = {name.casefold(): value for name, value in DEFAULTS.items()}
        with st.expander("PCU factors"):
            st.caption("Illustrative defaults. Enter the factors used for your survey.")
            for label in classes:
                factors[label] = st.number_input(label, min_value=0.0, max_value=1000.0,
                    value=known.get(label.casefold(), 1.0), step=0.05, key=f"pcu::{label}")

    if not directions or not classes or not (frame.direction.isin(directions) & frame.vehicle_class.isin(classes)).any():
        st.info("Select a direction and vehicle class combination present in the survey.")
        return
    detail, profile, peak = calculate(frame, directions, classes, factors, start, end)
    observed = detail.dropna(subset=["count"])
    total = int(observed["count"].sum())
    gaps = int(profile["missing"].gt(0).sum())
    st.caption("Example survey" if upload is None else f"Survey file · {upload.name}")

    cards = st.columns(3)
    cards[0].metric("Total observed vehicles", f"{total:,}" if not observed.empty else "—")
    cards[1].metric("Peak-hour volume", f"{peak[2]:,} veh" if peak else "—")
    cards[2].metric("Peak-hour PCUs", f"{peak[3]:,.2f}" if peak else "—")
    if gaps:
        with st.expander(f"{gaps} incomplete 15-minute intervals · View gaps", expanded=True):
            st.write(", ".join(tick_label(t) for t in profile.index[profile["missing"].gt(0)]))
            st.caption("Totals use observed counts. The peak search uses complete intervals only.")
    if peak is None:
        st.info("Peak hour unavailable. Four consecutive complete 15-minute intervals are required.")

    st.subheader("Traffic profile")
    fig = go.Figure(go.Scatter(x=profile.index, y=profile["count"].where(profile["missing"].eq(0)),
        mode="lines+markers", line=dict(color=TEAL, width=3), name="Complete interval"))
    incomplete = profile.loc[profile["missing"].gt(0)]
    if not incomplete.empty:
        fig.add_scatter(x=incomplete.index, y=incomplete["count"].fillna(0), mode="markers",
            marker=dict(color="#ab541f", symbol="x", size=9), name="Incomplete interval",
            hovertext=["No observed counts" if pd.isna(n) else f"Partial count: {n:,.0f}" for n in incomplete["count"]],
            hovertemplate="%{x|%H:%M}<br>%{hovertext}<extra></extra>")
    if peak:
        fig.add_vrect(x0=peak[0], x1=peak[1], fillcolor=TEAL, opacity=.16, line_width=0, layer="below")
        peak_end = tick_label(peak[1]) if peak[0].date() == peak[1].date() else "24:00"
        st.caption(f"Busiest 60 minutes · {tick_label(peak[0])}–{peak_end}. PCUs refer to this same hour.")
    fig.update_xaxes(tickformat="%H:%M", title="Interval start", range=[start, end+STEP])
    fig.update_yaxes(title="Vehicles / 15 min", rangemode="tozero")
    plot(fig, 390)

    mix, split = st.columns(2)
    with mix:
        st.subheader("Vehicle mix")
        counts = observed.groupby("vehicle_class", as_index=False)["count"].sum()
        if total:
            plot(px.pie(counts, names="vehicle_class", values="count", hole=.55, color_discrete_sequence=PALETTE))
        else:
            st.caption("No vehicles recorded in this selection.")
    with split:
        st.subheader("Direction volumes")
        counts = observed.groupby("direction", as_index=False)["count"].sum()
        plot(px.bar(counts, x="count", y="direction", orientation="h", labels={"count": "Observed vehicles", "direction": "Direction"},
                    color_discrete_sequence=[TEAL]))

    metrics = {"observed_vehicles": total if not observed.empty else None, "incomplete_intervals": gaps,
        "peak_start": peak[0].isoformat() if peak else None, "peak_end": peak[1].isoformat() if peak else None,
        "peak_vehicles": peak[2] if peak else None, "peak_pcus": round(peak[3], 4) if peak else None}
    export = detail.assign(pcu_factor=detail.vehicle_class.map(factors), **metrics)
    st.download_button("Download survey summary CSV", export.to_csv(index=False),
        "traffic-survey-summary.csv", "text/csv")

    with st.expander("Optional Groq summary"):
        st.caption("Generate a short narrative by sending only the dashboard totals and peak statistics to Groq.")
        key = st.text_input("Groq API key", type="password")
        if st.button("Generate summary", disabled=not key):
            try:
                st.write(groq_summary(key, metrics))
            except Exception:
                st.error("Groq could not generate the summary. Check your key and try again.")


if __name__ == "__main__":
    main()
