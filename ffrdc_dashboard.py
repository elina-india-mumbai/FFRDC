"""
FFRDC Funding Dashboard
Federal obligations to Federally Funded Research & Development Centers (FFRDCs)
FY2020–FY2026 · summed by RECIPIENT LOCATION · Source: USAspending.gov

Standalone page (FFRDC). This will be merged into a multipage app later, so the
API / map / recipients / trend code is deliberately kept identical to what the
Higher-Ed and Small-Business pages will use. The ONLY page-specific thing is
RECIPIENT_TYPE_CANDIDATES below.

Note: the exact recipient_type_names string USAspending expects for FFRDCs
can't be verified without hitting the live API, so the candidates are tried in
order and whichever returns data is used (and reported in the debug panel).
"""

import requests
import pandas as pd
import streamlit as st
import plotly.express as px

BASE = "https://api.usaspending.gov/api/v2"

# Display label -> official USAspending toptier agency NAME.
# The geography endpoint matches agencies by name, not by code.
AGENCIES = {
    "Department of Defense": "Department of Defense",
    "Department of Energy": "Department of Energy",
    "Department of Health and Human Services": "Department of Health and Human Services",
    "Department of Homeland Security": "Department of Homeland Security",
    "National Science Foundation": "National Science Foundation",
    "NASA": "National Aeronautics and Space Administration",
}
ALL_AGENCIES = "All agencies"

FY_RANGE = list(range(2020, 2027))  # FY2020 .. FY2026

# Candidate recipient_type_names values for FFRDCs, tried in order.
# The first one that returns non-zero data wins.
RECIPIENT_TYPE_CANDIDATES = [
    "federally_funded_research_and_development_corp",
    "Federally Funded Research and Development Corp",
    "Federally Funded Research and Development Center",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def fmt_money(v):
    if v is None or pd.isna(v):
        return "$0"
    if abs(v) >= 1e9:
        return f"${v / 1e9:.2f}B"
    if abs(v) >= 1e6:
        return f"${v / 1e6:.2f}M"
    if abs(v) >= 1e3:
        return f"${v / 1e3:.1f}K"
    return f"${v:,.0f}"


def fy_dates(fy):
    return {"start_date": f"{fy - 1}-10-01", "end_date": f"{fy}-09-30"}


def agency_filter(selection):
    """All six agencies (OR'd) when 'All agencies', else just the one."""
    names = (list(AGENCIES.values()) if selection == ALL_AGENCIES
             else [AGENCIES[selection]])
    return [{"type": "awarding", "tier": "toptier", "name": n} for n in names]


def build_filters(selection, fy, recipient_type, state_code=None):
    """Recipient-location-scoped filter block for a single FFRDC recipient type."""
    f = {
        "time_period": [fy_dates(fy)],
        "agencies": agency_filter(selection),
        "recipient_type_names": [recipient_type],
    }
    if state_code:
        f["recipient_locations"] = [{"country": "USA", "state": state_code}]
    return f


# ---------------------------------------------------------------------------
# Cached API calls
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def get_state_spending(selection, fy):
    """State choropleth data. Negotiates the FFRDC recipient-type string.
    Returns (DataFrame, used_recipient_type | None, attempts)."""
    attempts = []
    for rtype in RECIPIENT_TYPE_CANDIDATES:
        payload = {
            "scope": "recipient_location",
            "geo_layer": "state",
            "filters": build_filters(selection, fy, rtype),
        }
        try:
            r = requests.post(f"{BASE}/search/spending_by_geography/",
                              json=payload, timeout=60)
        except requests.RequestException as e:
            attempts.append((rtype, "REQ_ERR", str(e)[:200]))
            continue
        if not r.ok:
            attempts.append((rtype, r.status_code, r.text[:200]))
            continue
        df = pd.DataFrame(r.json().get("results", []))
        has_data = (
            not df.empty
            and "aggregated_amount" in df.columns
            and df["aggregated_amount"].fillna(0).abs().sum() > 0
        )
        attempts.append((rtype, 200, "returned data" if has_data else "empty"))
        if has_data:
            return df, rtype, attempts
    return pd.DataFrame(), None, attempts


@st.cache_data(ttl=3600, show_spinner=False)
def get_top_recipients(selection, fy, recipient_type, state_code=None, limit=15):
    if recipient_type is None:
        return pd.DataFrame()
    payload = {
        "category": "recipient",
        "filters": build_filters(selection, fy, recipient_type, state_code=state_code),
        "limit": limit,
    }
    r = requests.post(f"{BASE}/search/spending_by_category/recipient",
                      json=payload, timeout=60)
    if not r.ok:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:500]}")
    return pd.DataFrame(r.json().get("results", []))


@st.cache_data(ttl=3600, show_spinner=False)
def get_yearly_totals(selection, fy_start, fy_end, recipient_type, state_code=None):
    if recipient_type is None:
        return pd.DataFrame()
    rows = []
    for fy in range(fy_start, fy_end + 1):
        try:
            payload = {
                "scope": "recipient_location",
                "geo_layer": "state",
                "filters": build_filters(selection, fy, recipient_type,
                                         state_code=state_code),
            }
            resp = requests.post(f"{BASE}/search/spending_by_geography/",
                                 json=payload, timeout=60)
            if not resp.ok:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            df = pd.DataFrame(resp.json().get("results", []))
            if not df.empty and "aggregated_amount" in df.columns:
                total = df["aggregated_amount"].fillna(0).sum()
                rows.append({"Fiscal Year": f"FY{fy}", "Total Obligations": total})
        except Exception as e:
            st.warning(f"FY{fy} failed: {e}")
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------
st.set_page_config(page_title="FFRDC Funding Dashboard", layout="wide")
st.title("FFRDC Funding Dashboard")
st.caption(
    "Federal obligations to Federally Funded R&D Centers · FY2020–FY2026 · "
    "summed by recipient location · Source: USAspending.gov"
)

with st.sidebar:
    st.header("Filters")
    agency_selection = st.selectbox("Agency", [ALL_AGENCIES] + list(AGENCIES.keys()),
                                    index=0)
    fy = st.selectbox("Fiscal Year (snapshot)", FY_RANGE, index=len(FY_RANGE) - 2)
    st.divider()
    st.caption("Summed by **recipient location** (recipient's HQ state).")

st.info(f"**View:** FFRDC recipients · {agency_selection} · FY{fy} · recipient location")

# ----- Fetch state data (negotiates the FFRDC recipient-type code) -----
with st.spinner("Loading state-level data..."):
    try:
        state_df, used_type, attempts = get_state_spending(agency_selection, fy)
    except Exception as e:
        st.error(f"Failed to load state data: {e}")
        st.stop()

with st.expander("🔧 API debug (FFRDC recipient-type negotiation)", expanded=(used_type is None)):
    st.write(f"**Recipient type used:** `{used_type}`" if used_type
             else "**No candidate returned data.**")
    for rtype, status, msg in attempts:
        if status == 200 and msg == "returned data":
            st.success(f"`{rtype}` → 200, {msg} ✓")
        else:
            st.code(f"{rtype} → {status} ({msg})", language=None)

if used_type is None:
    st.error(
        "None of the candidate FFRDC recipient-type codes returned data. Tell me "
        "which candidate (if any) you'd expect, or I'll widen the candidate list. "
        "The codes tried are at the top of the file in RECIPIENT_TYPE_CANDIDATES."
    )
    st.stop()

# ----- Top-line metrics -----
total_obs = state_df["aggregated_amount"].fillna(0).sum()
n_states = int((state_df["aggregated_amount"].fillna(0) > 0).sum())

c1, c2, c3 = st.columns(3)
c1.metric("Total obligations", fmt_money(total_obs))
c2.metric("States/territories with activity", n_states)
c3.metric("Mean per state", fmt_money(total_obs / max(n_states, 1)))

# ----- Choropleth -----
st.subheader(f"Geographic distribution — recipient location (FY{fy})")
map_df = state_df.copy()
if "shape_code" in map_df.columns:
    map_df = map_df.rename(columns={"shape_code": "state"})

fig_map = px.choropleth(
    map_df,
    locations="state",
    locationmode="USA-states",
    color="aggregated_amount",
    hover_name="display_name" if "display_name" in map_df.columns else "state",
    color_continuous_scale="Viridis",
    scope="usa",
    labels={"aggregated_amount": "Obligations ($)"},
)
fig_map.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=480)
st.plotly_chart(fig_map, use_container_width=True)

st.caption(
    "ℹ️ Expect a sparse map: there are only ~41 FFRDCs nationally and they cluster "
    "in a handful of states (CA, NM, TN, MA, VA, IL). Empty states are normal, not a "
    "bug. US territories are included in totals but not drawn on the contiguous-US map."
)

# ----- State drill-down for recipients -----
st.subheader("Top FFRDC recipients")
states_with_activity = sorted(
    map_df[map_df["aggregated_amount"].fillna(0) > 0]["state"].dropna().unique()
)
state_pick = st.selectbox("Filter recipients by state",
                          ["(All states)"] + list(states_with_activity), index=0)
state_filter = None if state_pick == "(All states)" else state_pick

with st.spinner("Loading recipients..."):
    try:
        rec_df = get_top_recipients(agency_selection, fy, used_type,
                                    state_code=state_filter)
    except Exception as e:
        st.error(f"Failed to load recipients: {e}")
        rec_df = pd.DataFrame()

if rec_df.empty or "amount" not in rec_df.columns:
    st.info("No recipients match this selection.")
else:
    plot_df = rec_df.head(15).iloc[::-1]
    fig_rec = px.bar(
        plot_df, x="amount", y="name", orientation="h",
        labels={"amount": "Obligations ($)", "name": "Recipient"},
        text=plot_df["amount"].apply(fmt_money),
    )
    fig_rec.update_traces(textposition="outside")
    fig_rec.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=520)
    st.plotly_chart(fig_rec, use_container_width=True)
    with st.expander("Show raw recipient table"):
        show = rec_df.copy()
        if "amount" in show.columns:
            show["amount_fmt"] = show["amount"].apply(fmt_money)
        st.dataframe(show, use_container_width=True)

# ----- Multi-year trend -----
st.subheader("Multi-year trend (FY2020–FY2026)")
trend_pick = st.selectbox("Trend scope", ["(National total)"] + list(states_with_activity),
                          index=0, key="trend_scope")
trend_filter = None if trend_pick == "(National total)" else trend_pick

with st.spinner("Loading yearly trend..."):
    trend_df = get_yearly_totals(agency_selection, FY_RANGE[0], FY_RANGE[-1],
                                 used_type, state_code=trend_filter)

if trend_df.empty:
    st.info("No trend data available.")
else:
    fig_trend = px.line(trend_df, x="Fiscal Year", y="Total Obligations",
                        markers=True, labels={"Total Obligations": "Obligations ($)"})
    fig_trend.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=380)
    st.plotly_chart(fig_trend, use_container_width=True)

st.divider()
with st.expander("About this page"):
    st.markdown(
        "FFRDCs are R&D organizations funded by the government but operated under "
        "long-term contract by universities, nonprofits, or companies (e.g. JPL, "
        "Lincoln Laboratory, Los Alamos, RAND, MITRE). They are their own recipient "
        "category — neither higher-ed nor small business — so this page won't overlap "
        "with the other two.\n\n"
        "All figures are summed by **recipient location** (the recipient's HQ state), "
        "never place of performance. 'All agencies' sums DoD, DOE, HHS, DHS, NSF, and "
        "NASA in a single query; you can also pick one agency at a time."
    )
