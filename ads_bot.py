import streamlit as st
import anthropic
import pandas as pd
import requests
from datetime import datetime, timedelta
from facebook_business.api import FacebookAdsApi
from facebook_business.adobjects.adaccount import AdAccount

# ── Credentials from secrets ──────────────────────────────────────────────────
META_TOKEN    = st.secrets["META_TOKEN"]
AD_ACCOUNT_ID = st.secrets["AD_ACCOUNT_ID"]
ANTHROPIC_KEY = st.secrets["ANTHROPIC_KEY"]
IG_USER_ID    = st.secrets.get("IG_USER_ID", "")
GRAPH_BASE    = "https://graph.facebook.com/v19.0"

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(page_title="the7student Dashboard", page_icon="📊", layout="wide")
st.markdown("""
<style>
    [data-testid="stSidebar"] { background-color: #0D1B2A; }
    [data-testid="stSidebar"] * { color: #FFFFFF !important; }
    h1, h2, h3 { color: #2C4D76; }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; }
    .stTabs [data-baseweb="tab"] {
        background: #f0f4f8;
        border-radius: 6px 6px 0 0;
        padding: 8px 20px;
        font-weight: 600;
    }
    .stTabs [aria-selected="true"] {
        background: #2C4D76 !important;
        color: white !important;
    }
</style>
""", unsafe_allow_html=True)

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.title("the7student")
    st.caption("Ads & Analytics Dashboard")
    st.markdown("---")

    st.subheader("Ads Options")
    date_preset = st.selectbox("Date range", [
        "last_7d", "last_14d", "last_30d", "yesterday", "today"
    ], format_func=lambda x: {
        "last_7d": "Last 7 days", "last_14d": "Last 14 days",
        "last_30d": "Last 30 days", "yesterday": "Yesterday", "today": "Today"
    }[x])
    ads_level = st.selectbox("Breakdown", ["Campaign", "Ad Set", "Ad"])

    st.markdown("---")
    st.subheader("Instagram Options")
    reels_limit = st.slider("Reels to analyze", 10, 50, 25)
    manual_ig_id = st.text_input("IG User ID", value=IG_USER_ID, placeholder="17841XXXXXXXXX",
                                  help="Your Instagram Business Account ID")

    st.markdown("---")
    run_ads   = st.button("Analyze Ads", type="primary", use_container_width=True)
    run_ig    = st.button("Analyze Instagram", type="primary", use_container_width=True)
    debug_ig  = st.button("Debug IG Connection", use_container_width=True)

# ── Tabs ──────────────────────────────────────────────────────────────────────
st.title("the7student Dashboard")
tab_ads, tab_ig = st.tabs(["Meta Ads", "Instagram Analytics"])

# ═════════════════════════════════════════════════════════════════════════════
# HELPERS: META ADS
# ═════════════════════════════════════════════════════════════════════════════
def date_range(preset):
    today = datetime.today()
    m = {
        "last_7d":  (today - timedelta(days=7),  today),
        "last_14d": (today - timedelta(days=14), today),
        "last_30d": (today - timedelta(days=30), today),
        "yesterday":(today - timedelta(days=1),  today - timedelta(days=1)),
        "today":    (today, today),
    }
    s, e = m[preset]
    return s.strftime("%Y-%m-%d"), e.strftime("%Y-%m-%d")

def fetch_ads_insights(since, until, level):
    FacebookAdsApi.init(access_token=META_TOKEN)
    account = AdAccount(AD_ACCOUNT_ID)
    name_field = {"Campaign": "campaign_name", "Ad Set": "adset_name", "Ad": "ad_name"}[level]
    api_level  = {"Campaign": "campaign",      "Ad Set": "adset",      "Ad": "ad"}[level]
    fields = [
        name_field, "spend", "impressions", "reach", "clicks",
        "ctr", "cpc", "cpm", "frequency",
        "actions", "cost_per_action_type", "purchase_roas", "objective",
    ]
    params = {
        "time_range": {"since": since, "until": until},
        "level": api_level,
        "fields": fields,
    }
    return list(account.get_insights(params=params)), name_field

def parse_ads(insights, name_field, level):
    rows = []
    for i in insights:
        row = {
            level:               i.get(name_field, "N/A"),
            "Spend (£)":         round(float(i.get("spend", 0) or 0), 2),
            "Impressions":       int(i.get("impressions", 0) or 0),
            "Reach":             int(i.get("reach", 0) or 0),
            "Clicks":            int(i.get("clicks", 0) or 0),
            "CTR (%)":           round(float(i.get("ctr", 0) or 0), 2),
            "CPC (£)":           round(float(i.get("cpc", 0) or 0), 2),
            "CPM (£)":           round(float(i.get("cpm", 0) or 0), 2),
            "Frequency":         round(float(i.get("frequency", 0) or 0), 2),
            "Purchases":         0,
            "Cost/Purchase (£)": None,
            "ROAS":              None,
        }
        for a in (i.get("actions") or []):
            if a.get("action_type") == "purchase":
                row["Purchases"] = int(float(a.get("value", 0)))
        for a in (i.get("cost_per_action_type") or []):
            if a.get("action_type") == "purchase":
                row["Cost/Purchase (£)"] = round(float(a.get("value", 0)), 2)
        roas = i.get("purchase_roas") or []
        if roas:
            row["ROAS"] = round(float(roas[0].get("value", 0)), 2)
        rows.append(row)
    return pd.DataFrame(rows)

def ads_recommendations(df, level, date_label):
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    totals = {
        "spend":    df["Spend (£)"].sum(),
        "buys":     df["Purchases"].sum(),
        "ctr":      df["CTR (%)"].mean(),
        "cpm":      df["CPM (£)"].mean(),
        "cpc":      df["CPC (£)"].mean(),
        "freq":     df["Frequency"].mean(),
        "cpp":      df["Cost/Purchase (£)"].dropna().mean() if df["Cost/Purchase (£)"].notna().any() else "N/A",
        "roas":     df["ROAS"].dropna().mean() if df["ROAS"].notna().any() else "N/A",
    }
    prompt = f"""You are a senior Meta ads strategist. Analyze this data for the7student, an IB education brand.

CAMPAIGN CONTEXT:
- Goal: Sell IB Biology M26 (May 2026) courses
- Audience: IB Biology students 13-24, top cities: Singapore, Hong Kong, Dubai, Toronto
- Value-based lookalike audience uploaded (bio revision pack buyers = highest value)
- Brand: 25K+ Instagram followers

DATA ({date_label}, {level} level):
{df.to_string(index=False)}

TOTALS: Spend £{totals['spend']:.2f} | Purchases {totals['buys']} | CTR {totals['ctr']:.2f}% | CPM £{totals['cpm']:.2f} | CPC £{totals['cpc']:.2f} | Frequency {totals['freq']:.2f} | Cost/Purchase {totals['cpp']} | ROAS {totals['roas']}

BENCHMARKS (education): Good CTR >1.5%, CPM <£8, CPC <£0.80, Frequency 1.5-3.5, ROAS >3x

## Overall Assessment
(2-3 sentences)

## What's Working

## Immediate Issues

## Action Steps (Priority Order)

## Budget Recommendation

Be direct. No fluff. Specific Ads Manager actions only."""
    msg = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=1200,
        messages=[{"role": "user", "content": prompt}]
    )
    return msg.content[0].text

# ═════════════════════════════════════════════════════════════════════════════
# HELPERS: INSTAGRAM
# ═════════════════════════════════════════════════════════════════════════════
def graph(endpoint, params=None):
    p = {"access_token": META_TOKEN}
    if params:
        p.update(params)
    r = requests.get(f"{GRAPH_BASE}/{endpoint}", params=p)
    r.raise_for_status()
    return r.json()

def get_ig_user_id(manual_ig_id=None):
    """Get Instagram Business Account ID, trying multiple methods."""
    if manual_ig_id:
        return manual_ig_id

    # Method 1: via Facebook Pages
    try:
        pages = graph("me/accounts", {"fields": "id,name,instagram_business_account"})
        for page in pages.get("data", []):
            ig = page.get("instagram_business_account")
            if ig:
                return ig["id"]
    except Exception:
        pass

    # Method 2: directly on the user token
    try:
        me = graph("me", {"fields": "instagram_business_account"})
        ig = me.get("instagram_business_account")
        if ig:
            return ig["id"]
    except Exception:
        pass

    raise ValueError(
        "Could not find your Instagram Business Account automatically. "
        "Please enter your IG User ID manually in the sidebar."
    )

def get_ig_account_info(ig_id):
    return graph(ig_id, {"fields": "username,followers_count,media_count,biography,profile_picture_url"})

def get_reels(ig_id, limit):
    data = graph(f"{ig_id}/media", {
        "fields": "id,caption,media_type,timestamp,like_count,comments_count,permalink,thumbnail_url",
        "limit": limit
    })
    return [m for m in data.get("data", []) if m.get("media_type") in ("REEL", "VIDEO")]

def get_reel_insights(media_id):
    try:
        data = graph(f"{media_id}/insights", {
            "metric": "plays,reach,impressions,shares,saved,total_interactions"
        })
        result = {}
        for item in data.get("data", []):
            result[item["name"]] = item["values"][0]["value"] if item.get("values") else item.get("value", 0)
        return result
    except Exception:
        return {}

def build_reels_df(reels):
    rows = []
    for r in reels:
        insights = get_reel_insights(r["id"])
        caption = (r.get("caption") or "")
        first_line = caption.split("\n")[0][:80]
        rows.append({
            "Date":         r.get("timestamp", "")[:10],
            "Caption":      first_line,
            "Plays":        insights.get("plays", 0),
            "Reach":        insights.get("reach", 0),
            "Impressions":  insights.get("impressions", 0),
            "Likes":        r.get("like_count", 0),
            "Comments":     r.get("comments_count", 0),
            "Shares":       insights.get("shares", 0),
            "Saves":        insights.get("saved", 0),
            "Link":         r.get("permalink", ""),
            "_full_caption": caption,
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df["Engagement"] = df["Likes"] + df["Comments"] + df["Shares"] + df["Saves"]
        df["Eng Rate (%)"] = df.apply(
            lambda x: round(x["Engagement"] / x["Reach"] * 100, 2) if x["Reach"] > 0 else 0, axis=1
        )
    return df

def ig_theme_analysis(df):
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

    df_sorted = df.sort_values("Plays", ascending=False)
    top    = df_sorted.head(8)
    bottom = df_sorted.tail(8)

    def fmt(rows):
        out = []
        for _, r in rows.iterrows():
            out.append(
                f"Plays: {r['Plays']} | Likes: {r['Likes']} | Saves: {r['Saves']} | Shares: {r['Shares']} | EngRate: {r['Eng Rate (%)']}%\nCaption: {r['_full_caption'][:300]}"
            )
        return "\n\n".join(out)

    prompt = f"""You are a social media strategist specializing in IB education content. Analyze what makes reels perform better for the7student (IB tutoring brand, 25K+ IG followers, audience: IB students 13-24).

TOP PERFORMING REELS:
{fmt(top)}

BOTTOM PERFORMING REELS:
{fmt(bottom)}

Analyze and provide:

## Hook Patterns
What words/phrases/structures appear in high-performing captions? What hooks work?

## Topics That Perform
What subject matter, themes, or angles drive more plays and saves?

## Topics That Underperform
What to avoid or reframe?

## Caption Formula
Based on the data, what does a high-performing caption look like for this account?

## 3 Specific Content Ideas
Concrete reel ideas based on what's working, ready to film.

Be specific. Reference actual words from the captions. No generic advice."""

    msg = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}]
    )
    return msg.content[0].text

# ═════════════════════════════════════════════════════════════════════════════
# TAB 1: META ADS
# ═════════════════════════════════════════════════════════════════════════════
with tab_ads:
    if not run_ads:
        st.info("Select your options in the sidebar and click **Analyze Ads**.")
    else:
        since, until = date_range(date_preset)
        date_label = {
            "last_7d": "Last 7 days", "last_14d": "Last 14 days",
            "last_30d": "Last 30 days", "yesterday": "Yesterday", "today": "Today"
        }[date_preset]

        with st.spinner("Fetching Meta Ads data..."):
            try:
                insights, name_field = fetch_ads_insights(since, until, ads_level)
            except Exception as e:
                st.error(f"Meta Ads API error: {e}")
                st.stop()

        if not insights:
            st.warning("No data for this date range. Check that your campaign has run.")
        else:
            df = parse_ads(insights, name_field, ads_level)

            st.subheader("Summary")
            c1, c2, c3, c4, c5, c6 = st.columns(6)
            c1.metric("Total Spend",    f"£{df['Spend (£)'].sum():.2f}")
            c2.metric("Purchases",      int(df["Purchases"].sum()))
            c3.metric("Avg CTR",        f"{df['CTR (%)'].mean():.2f}%")
            c4.metric("Avg CPM",        f"£{df['CPM (£)'].mean():.2f}")
            c5.metric("Avg Frequency",  f"{df['Frequency'].mean():.2f}")
            avg_roas = df["ROAS"].dropna().mean()
            c6.metric("Avg ROAS",       f"{avg_roas:.2f}x" if pd.notna(avg_roas) else "N/A")

            st.markdown("---")
            st.subheader(f"{ads_level} Breakdown")
            st.dataframe(df.drop(columns=["Cost/Purchase (£)", "ROAS"] if df["ROAS"].isna().all() else []),
                         use_container_width=True, hide_index=True)

            st.markdown("---")
            st.subheader("AI Recommendations")
            with st.spinner("Claude is analyzing your ads..."):
                rec = ads_recommendations(df, ads_level, date_label)
            st.markdown(rec)

# ═════════════════════════════════════════════════════════════════════════════
# TAB 2: INSTAGRAM ANALYTICS
# ═════════════════════════════════════════════════════════════════════════════
with tab_ig:
    if debug_ig:
        st.subheader("IG Debug Info")
        try:
            pages = graph("me/accounts", {"fields": "id,name,instagram_business_account"})
            st.write("**Pages returned by token:**")
            st.json(pages)
        except Exception as e:
            st.error(f"me/accounts failed: {e}")
        try:
            me = graph("me", {"fields": "id,name,instagram_business_account"})
            st.write("**me endpoint:**")
            st.json(me)
        except Exception as e:
            st.error(f"me failed: {e}")
        st.stop()

    if not run_ig:
        st.info("Select your options in the sidebar and click **Analyze Instagram**.")
    else:
        with st.spinner("Connecting to Instagram..."):
            try:
                ig_id = get_ig_user_id(manual_ig_id or None)
                info  = get_ig_account_info(ig_id)
            except Exception as e:
                st.error(f"Instagram API error: {e}")
                st.info("Make sure your token has `pages_read_engagement` and `instagram_basic` permissions.")
                st.stop()

        st.subheader(f"@{info.get('username', 'your account')}")
        c1, c2 = st.columns(2)
        c1.metric("Followers", f"{info.get('followers_count', 0):,}")
        c2.metric("Total Posts", f"{info.get('media_count', 0):,}")

        st.markdown("---")

        with st.spinner(f"Fetching last {reels_limit} reels and their metrics..."):
            try:
                reels = get_reels(ig_id, reels_limit)
                if not reels:
                    st.warning("No reels found on this account.")
                    st.stop()
                df_ig = build_reels_df(reels)
            except Exception as e:
                st.error(f"Error fetching reels: {e}")
                st.stop()

        st.subheader(f"Last {len(df_ig)} Reels Performance")

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Avg Plays",      f"{df_ig['Plays'].mean():,.0f}")
        c2.metric("Avg Reach",      f"{df_ig['Reach'].mean():,.0f}")
        c3.metric("Avg Saves",      f"{df_ig['Saves'].mean():,.0f}")
        c4.metric("Avg Eng Rate",   f"{df_ig['Eng Rate (%)'].mean():.2f}%")

        display_cols = ["Date", "Caption", "Plays", "Reach", "Likes", "Comments", "Shares", "Saves", "Eng Rate (%)", "Link"]
        st.dataframe(
            df_ig[display_cols].sort_values("Plays", ascending=False),
            use_container_width=True, hide_index=True,
            column_config={"Link": st.column_config.LinkColumn("Link")}
        )

        st.markdown("---")
        st.subheader("Theme & Word Analysis")
        with st.spinner("Claude is analyzing your content patterns..."):
            analysis = ig_theme_analysis(df_ig)
        st.markdown(analysis)
