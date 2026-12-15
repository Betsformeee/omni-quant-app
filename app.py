"""Omni Game Day • mobile dashboard for the scheduled research worker."""
from datetime import datetime
from decimal import Decimal
from html import escape
from pathlib import Path
import os

import streamlit as st
import config
from always_on_logic import (SPORTS,VENUES,active_picks,display_price,filtered,fresh,hedge,ticket_for_venue)
from dashboard_helpers import ROOT,odds_key
from live_odds import instant
from mobile_uploads import uploads
from worker_dashboard_io import fetch_github,manual_grade,manual_scan,parse_native,read_local

st.set_page_config(page_title="Game Day",page_icon="◔",layout="centered",initial_sidebar_state="collapsed")
st.markdown("""
<style>
:root { color-scheme:dark; }
.stApp { background:radial-gradient(ellipse at 30% 0%,#09241c 0%,transparent 38%),radial-gradient(ellipse at 95% 4%,#081a34 0%,transparent 36%),#000; }
[data-testid="stHeader"]{background:transparent}
[data-testid="stMainBlockContainer"]{max-width:700px;padding-top:1.65rem;padding-bottom:3.5rem}
.watch-hero{padding:1.2rem 1.25rem;border:1px solid #34413e;border-radius:18px;background:linear-gradient(130deg,#19302ccc,#111317ed 63%);backdrop-filter:blur(18px);box-shadow:0 16px 44px #0009}
.watch-hero small{color:#a8c2b0;font-size:.75rem;font-weight:650;letter-spacing:.14em}
.watch-hero h1{color:#fff;font-weight:740;font-size:clamp(2.15rem,10vw,3.6rem);letter-spacing:-.065em;line-height:1.02;margin:.22rem 0 .62rem}
.watch-hero p{color:#b5c0bd;margin:0;font-size:.9rem}
.watch-chip{display:inline-flex;border-radius:999px;padding:.18rem .55rem;background:#0a84ff22;border:1px solid #0a84ff66;color:#7bbcff;font-weight:660;font-size:.72rem}
.watch-chip.green{background:#30d15822;border-color:#30d15866;color:#8be7a4}
[data-testid="stVerticalBlockBorderWrapper"]{border-radius:18px;background:linear-gradient(160deg,#151820dc,#101215df);box-shadow:0 8px 22px #0003;backdrop-filter:blur(12px)}
[data-testid="stMetric"]{font-variant-numeric:tabular-nums;border:1px solid #252831;border-radius:14px;padding:.45rem .56rem;background:#14151a}
[data-testid="stMetricValue"]{font-size:clamp(.9rem,4.4vw,1.55rem)}
[data-testid="stMetricLabel"] p{font-size:.74rem}
.stButton>button{min-height:44px;border-radius:999px;font-weight:680}
.stButton>button[kind="primary"]{color:white;background:#0867c9;border-color:#0a84ff}
[data-testid="stSegmentedControl"] button{border-radius:999px;min-height:34px}
[data-testid="stTabs"] [role="tablist"]{gap:3px}
[data-testid="stTabs"] [role="tab"]{min-height:45px;padding-inline:clamp(3px,1.5vw,11px)}
[data-testid="stTabs"] [role="tab"] p{font-size:clamp(.72rem,3vw,.93rem)}
[data-testid="stText"],[data-testid="stText"] pre{white-space:pre-wrap!important;overflow-wrap:anywhere}
.watch-ring{float:right;margin:.06rem 0 .2rem .6rem;display:grid;place-items:center;border-radius:50%;width:57px;height:57px;background:conic-gradient(#30D158 var(--pct),#2c333a 0)}
.watch-ring span{border-radius:50%;width:48px;height:48px;display:grid;place-items:center;background:#111317;color:#baf6bf;font-size:.81rem;font-variant-numeric:tabular-nums;font-weight:750}
@media(max-width:540px){
 [data-testid="stMainBlockContainer"]{padding:.95rem .8rem 2.6rem}
 .watch-hero{padding:1.03rem}
 div[data-testid="stHorizontalBlock"]:has(>div[data-testid="stColumn"] [data-testid="stMetric"]){flex-wrap:nowrap;gap:.35rem}
 div[data-testid="stHorizontalBlock"]:has(>div[data-testid="stColumn"] [data-testid="stMetric"])>div[data-testid="stColumn"]{min-width:0!important;flex:1 1 0!important;width:0!important}
 [data-testid="stMetric"]{padding:.42rem .35rem}
}
</style>
<div class="watch-hero"><small>OMNI GAME DAY</small><h1>Game Day</h1>
<p>Fresh lines. Real matchups. A clear reason to play or pass.</p></div>
""",unsafe_allow_html=True)

def secret(name):
    try:return st.secrets[name]
    except (KeyError,FileNotFoundError):return ""
    except Exception as exc:
        from streamlit.errors import StreamlitSecretNotFoundError
        if isinstance(exc,StreamlitSecretNotFoundError):return ""
        raise

def display_time(s):
    if (t:=instant(s)):return t.astimezone(config.EASTERN).strftime("%I:%M %p ET")
    return "time unavailable"

def usd(v):
    try:return f"${Decimal(str(v)):,.2f}"
    except Exception:return "—"

def age_label(when,now):
    t=instant(when)
    if not t:return "No saved update yet."
    mins=max(0,int((now-t).total_seconds()//60))
    return "Last updated just now" if not mins else f"Last updated {mins} min ago"

@st.cache_data(ttl=35,show_spinner=False)
def cloud_card(repo,_token):
    # Token stays out of the cache key; repo is namespaced by a stable auth fingerprint below.
    return fetch_github(repo.split("|",1)[0],_token)

def choose_card(local,remote,selection,venue):
    def match(d):
        if not d:return False
        return d.get("sports_filter","All") in ("All",selection) and d.get("app_filter","All") in ("All",venue)
    candidates=[d for d in (local,remote) if match(d) and instant(d.get("scan_at"))]
    return max(candidates,key=lambda d:instant(d["scan_at"])) if candidates else {}

def card(p,opened=False):
    grade=float(p["confidence"])
    clazz=" green" if p.get("line_moved") else ""
    chip="Price lag checked" if p.get("line_moved") else "Prime window · fresh quote" if fresh(p.get("quote_at"),datetime.now(config.EASTERN),5) else "Checked price"
    with st.container(border=True):
        st.markdown(f'<div class="watch-ring" style="--pct:{min(100,max(0,grade*10)):.1f}%" aria-label="Confidence {grade:.1f} out of ten"><span>{grade:.1f}</span></div><span class="watch-chip{clazz}">{chip}</span>',unsafe_allow_html=True)
        st.caption(f"{p['sport']} · {p['matchup']}")
        st.markdown("#### "+escape(p["pick"]))
        a,b=st.columns(2)
        a.metric("Price / line",display_price(p))
        b.metric("For this play", "Ticket only" if p.get("slip_only") else usd(p.get("budget_usd")))
        st.caption(f"{p['verified_venue']} · checked {display_time(p.get('quote_at'))} · confidence {grade:.1f}/10 is a research grade, not a win chance.")
        with st.expander("How I Read This Game",expanded=opened):
            if p.get("pace_preview"):st.write(p["pace_preview"])
            if p.get("head_to_head"):st.caption("Who’s better in this matchup?")
            for reason in p.get("facts",[]):st.write(reason)
            if p.get("learning_note"):st.caption(p["learning_note"])
            if p.get("books"):
                st.caption("Pinnacle, DraftKings, and FanDuel all backed the exact side or line when checked.")
                st.write(" · ".join(f"{b['book']} {b['price']:+d}" for b in p["books"]))
            for label,link in p.get("sources",{}).items():
                if isinstance(link,str) and link.startswith("https://"):st.link_button(label,link)
            link=p.get("price",{}).get("url")
            if link and link.startswith("https://"):st.link_button("Open "+p["verified_venue"],link)

root=Path(os.getenv("SCANNER_DATA_DIR") or ROOT/"worker_data")
token=secret("SCANNER_GITHUB_TOKEN") or os.getenv("SCANNER_GITHUB_TOKEN","")
repo=secret("SCANNER_GITHUB_REPO") or os.getenv("SCANNER_GITHUB_REPO","")
key=odds_key(secret,os.getenv,config.ODDS_API_KEY)
with st.container(border=True):
    sport=st.segmented_control("Sport",SPORTS,default="All",key="sport")
    venue=st.segmented_control("App",("All",*VENUES),default="All",key="venue")
    sport=sport or "All";venue=venue or "All"
    go=st.button("Refresh Right Now",type="primary",width="stretch",key="run_scan")
    with st.expander("Your settings"):
        bankroll=st.number_input("Betting budget ($)",min_value=100.0,max_value=1_000_000.0,value=5000.,step=100.)
        size=st.selectbox("Ticket size",("Auto","2 legs","3 legs","4 legs","5 legs"),key="size")
    if not key and not token:st.caption("Add a private sports key for manual scans or connect your saved worker results.")
if go:
    try:
        with st.spinner("Checking games, lineups, and current prices…"):
            data=manual_scan(root,bankroll,sport,venue,key,st.session_state.get("board",[]),st.session_state.get("native_quotes"))
        st.session_state.latest=data
        st.success(f"Refresh complete. {len(data['picks'])} picks cleared the checks.")
    except (RuntimeError,ValueError) as exc:st.error(str(exc))

@st.fragment(run_every="45s")
def feed_view():
    from hashlib import sha256
    cloud=cloud_card(repo+"|"+sha256(token.encode()).hexdigest()[:16],token) if token and repo else {}
    local=st.session_state.get("latest") or read_local(root)
    data=choose_card(local,cloud,sport,venue)
    now=datetime.now(config.EASTERN)
    if data:
        if data.get("worker")=="scheduled":
            suffix="Auto-Scanning 24/7" if fresh(data.get("scan_at"),now,22) else "Scheduled feed delayed"
        else:suffix="Manual refresh"
        st.caption(age_label(data.get("scan_at"),now)+" — "+suffix)
        if data.get("status")=="no_key":st.info("The worker is running without a private odds key, so nothing can be verified.")
        elif not fresh(data.get("scan_at"),now,22):st.info("Those prices are too old to use. Wait for the next update or tap refresh.")
        elif data.get("stats",{}).get("coverage_limited"):st.caption("The worker paused some feed calls to protect your plan limit.")
    else: st.info("No saved card for this view. Tap refresh, or connect your private worker results.")
    picks=active_picks(data,now)
    choices=filtered(picks,venue,sport)
    native=[x for x in data.get("native_tickets",[]) if fresh(x.get("quote_at"),now,12)]
    chosen_size="auto" if size=="Auto" else size[0]
    tabs=st.tabs(("Parlays","Singles","Daily Ladder","My Record"))
    with tabs[0]:
        st.subheader("Today’s Smart Parlays")
        play=ticket_for_venue(choices,native,bankroll,venue,sport,chosen_size)
        with st.container(border=True):
            st.markdown("### "+play["title"])
            st.write(play["why"])
            if play["legs"]:
                st.caption(f"Suggested total: {usd(play['budget_usd'])} · "+str(play.get("where") or play["legs"][0]["verified_venue"]))
                if play.get("quoted_payout"):st.write("Quoted payout: **"+str(play["quoted_payout"])+"**")
                if len(play["legs"])>1:
                    st.caption("Copy Slip · tap the copy icon")
                    st.code("\n".join(f"{x['pick']} | {x['verified_venue']} | {display_price(x)}" for x in play["legs"]),language=None)
        for p in play["legs"]:card(p)
        uploads()
        with st.expander("Add a current Underdog ticket quote"):
            st.caption("An upload must include the exact line IDs, time, and quoted payout. Screenshots never create payout terms.")
            upload=st.file_uploader("Ticket quotes",type=["json"],key="native_upload")
            if upload is not None:
                try:
                    st.session_state.native_quotes=parse_native(upload.getvalue())
                    st.success("Ticket quotes added for the next refresh.")
                except ValueError as exc:
                    st.session_state.pop("native_quotes",None);st.error(str(exc))
            else:st.session_state.pop("native_quotes",None)
    with tabs[1]:
        st.subheader("Top Singles & Player Matchups")
        if not choices:st.info("Nothing cleared the matchup, injury and price checks in this view.")
        for p in choices[:15]:card(p)
        with st.expander("What I checked"):
            for reason in data.get("notes",[]):st.text(reason)
            for reason,n in data.get("rejected",[]):st.write(f"Skipped {n}: {reason}.")
    with tabs[2]:
        st.subheader("Daily Ladder")
        st.caption("$10 → $20 → $40 is an illustration if every play wins at even money. Real prices vary; one loss can end it.")
        straight=next((p for p in choices if not p.get("slip_only")),None)
        if straight:card(straight)
        else:st.info("No straight play qualified. No ladder step today.")
        with st.expander("Profit Check · Opposite Sides"):
            st.caption("Works only if the two sides cover every outcome and settle the same way. Fees, ties, changes and voids can erase the result.")
            with st.form("hedge_form"):
                stake=st.number_input("First bet ($)",min_value=.01,max_value=100000.0,value=10.)
                a=st.text_input("First price",value="+120")
                b=st.text_input("Opposite price",value="-105")
                used=st.form_submit_button("Check Both Outcomes",width="stretch")
            if used:
                try:
                    h=hedge(stake,a,b)
                    st.write(f"Opposite-side amount: **{usd(h['second_stake'])}**")
                    st.write(f"Before fees: {usd(h['original_wins'])} if the first side wins, or {usd(h['opposite_wins'])} if the other side wins.")
                    if Decimal(h["worst_case"])<=0:st.caption("These prices don’t lock in a profit.")
                except ValueError as exc:st.error(str(exc))
    with tabs[3]:
        st.subheader("My Record & What I’m Learning")
        st.caption("Tracked research picks, not your sportsbook balance. A push does not count as a win or loss.")
        report=data.get("performance",{});allrow=report.get("results",{}).get("ALL",{})
        a,b,c=st.columns(3)
        a.metric("Checked results",str(report.get("settled",0)))
        b.metric("Win rate","—" if allrow.get("win_pct") is None else f"{allrow['win_pct']:.1f}%")
        c.metric("Tracked profit","—" if not allrow else usd(report.get("paper_profit_usd",0.)))
        st.caption(f"{report.get('pending',0)} still open")
        if allrow.get("roi_pct") is not None:st.caption(f"Net return on tracked amounts: {allrow['roi_pct']:+.1f}%.")
        if st.button("Check Yesterday’s Results",width="stretch",key="grade_yesterday"):
            try:
                outcome=manual_grade(root)
                st.success(f"{outcome['updated']} newly checked locally. The next worker update refreshes the summary.")
            except RuntimeError as exc:st.error(str(exc))
        learned=data.get("learning",{}).get("groups",[])
        if not learned:st.info("Not enough finished picks to learn from yet. No weights have changed.")
        for g in sorted(learned,key=lambda x:(x.get("status")=="learning",-x["count"]))[:15]:
            wording={"hot":"Small confidence bump","cold":"Tighter price check","learning":"Still collecting results"}.get(g["status"],"Still collecting results")
            with st.container(border=True):
                st.write(f"**{g['label']}** · {g['wins']}/{g['count']} wins")
                st.caption(wording+" · Never replaces today’s checks.")
feed_view()
