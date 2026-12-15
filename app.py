"""Streamlit's mobile-first, read-only Syndicate Terminal."""
from datetime import datetime
from io import BytesIO
from pathlib import Path
import hashlib
import os
import shutil
import subprocess

import streamlit as st
from PIL import Image, ImageOps, UnidentifiedImageError
import config
from auto_grader import audit
from risk_manager import ledger_rows
from dashboard_helpers import (
    ROOT, TABS, PLATFORMS, odds_key, read_snapshot, maker_target, maker_units, quote_units,
    parse_csv, parse_payouts, validate_rows, run_dashboard_scan, grade_yesterday,
)

st.set_page_config(page_title="Omni • Syndicate Terminal",page_icon="◈",layout="centered",initial_sidebar_state="collapsed")
st.markdown("""
<style>
:root {color-scheme:dark}
.stApp{background:radial-gradient(ellipse at 50% -7%,#17372f 0,transparent 30%),#0a0f18}
[data-testid="stMainBlockContainer"]{max-width:740px;padding-top:2rem;padding-bottom:4rem}
[data-testid="stHeader"]{background:transparent}
.omni-head{border:1px solid #26433f;border-radius:22px;padding:1.35rem 1.4rem 1.2rem;background:linear-gradient(135deg,#132a26,#111b2a 74%);box-shadow:0 12px 28px #0004}
.omni-kicker{color:#85f3cb;font:600 .72rem ui-monospace,monospace;letter-spacing:.19em}
.omni-head h1{color:#f2f7f8;font-size:clamp(1.65rem,6vw,2.75rem);letter-spacing:-.06em;line-height:1.1;margin:.42rem 0}
.omni-head p{color:#bbccd7;margin:.45rem 0 0;font-size:.92rem}
[data-testid="stVerticalBlockBorderWrapper"]{border-radius:15px}
[data-testid="stMetric"]{background:#14212e;border:1px solid #29394e;border-radius:13px;padding:.6rem .75rem}
[data-testid="stMetricValue"]{font-variant-numeric:tabular-nums;font-size:clamp(1rem,4vw,1.6rem)}
[data-testid="stMetricLabel"] p{font-size:.76rem}
.stButton>button{min-height:48px;border-radius:12px;font-weight:690}
.stButton>button[kind="primary"]{background:#63e9b7;color:#0a1a14;border-color:#63e9b7;box-shadow:0 4px 22px #46d8a32b}
.stTabs [role="tablist"]{gap:5px;flex-wrap:nowrap}
.stTabs [role="tab"]{min-height:44px;padding-inline:clamp(3px,2vw,12px);font-weight:650;white-space:nowrap}
.stTabs [role="tab"] p{font-size:clamp(.8rem,3.15vw,.98rem)}
[data-testid="stFileUploaderDropzone"]{padding:.75rem}
[data-testid="stText"],[data-testid="stText"] pre{white-space:pre-wrap!important;overflow-wrap:anywhere}
@media (max-width:560px){
 [data-testid="stMainBlockContainer"]{padding:1.05rem .85rem 3rem}
 .omni-head{padding:1.05rem;border-radius:17px}
 div[data-testid="stHorizontalBlock"]:has(>div[data-testid="stColumn"] [data-testid="stMetric"]){flex-wrap:nowrap;gap:.35rem}
 div[data-testid="stHorizontalBlock"]:has(>div[data-testid="stColumn"] [data-testid="stMetric"])>div[data-testid="stColumn"]{min-width:0!important;flex:1 1 0!important;width:0!important}
 [data-testid="stMetric"]{padding:.45rem .35rem}
}
</style>
<div class="omni-head"><div class="omni-kicker">◈ OMNI RESEARCH TERMINAL</div>
<h1>Syndicate Terminal</h1><p>Markets, DFS and graded results. One screen.</p></div>
""",unsafe_allow_html=True)

def secret(name):
    # Missing TOML is normal in local installs.
    try:return st.secrets[name]
    except (KeyError,FileNotFoundError):return ""
    except Exception as exc:
        from streamlit.errors import StreamlitSecretNotFoundError
        if isinstance(exc,StreamlitSecretNotFoundError):return ""
        raise

def fmt_percent(value,sign=False):
    if value is None:return "—"
    return f"{value:+.1%}" if sign else f"{value:.1%}"

def plain(value):
    return str(value if value is not None else "").replace("\x00","")

def show_cards(rows,edge,bankroll,shield):
    groups={"At the scan price":[],"Resting maker limits":[],"Rule review":[],"Below filter":[]}
    for m in rows:
        take=m.get("taker_edge")
        target=maker_target(m)
        bucket=("Rule review" if m.get("warning") else
                "At the scan price" if take is not None and take>=edge else
                "Resting maker limits" if target else "Below filter")
        groups[bucket].append((m,target))
    ux=lambda row:row[0].get("taker_edge") if row[0].get("taker_edge") is not None else -99
    for k in groups:groups[k].sort(key=ux,reverse=True)
    view=st.selectbox("Exchange view",list(groups),index=0 if groups["At the scan price"] else 1)
    records=groups[view]
    st.caption(f"{len(groups['At the scan price'])} at scan price · {len(groups['Resting maker limits'])} maker targets · {len(groups['Rule review'])} rule reviews")
    if not records:
        st.info("No contracts in this view for this snapshot.")
    for m,target in records[:30]:
        with st.container(border=True):
            st.caption(f"{m['platform'].upper()}  /  {m.get('display_side',m.get('side',''))}")
            st.text(plain(m["title"]))
            a,b,c=st.columns(3)
            a.metric("Depth price",f"{m['price']*100:.1f}¢")
            b.metric("Fair",fmt_percent(m.get("fair")))
            c.metric("Take edge",fmt_percent(m.get("taker_edge"),True))
            if m.get("warning"):st.warning(plain(m["warning"]))
            else:
                take=m.get("taker_edge")
                if take is not None and take>=edge:
                    units=quote_units(m.get("fair"),m.get("all_in"),shield)
                    st.caption(f"Take model size: {units:.3f}u · ${units*bankroll/100:,.2f}")
                if target:
                    mu=maker_units(m,target,shield)
                    st.write(f"**Resting maker: {target}¢ maximum** at +3.5 pp or better")
                    st.caption(f"{mu:.3f}u · ${mu*bankroll/100:,.2f} modeled · {m.get('quantity','—')} contracts used for the fee estimate")
            if m.get("books"):st.caption("Consensus: "+", ".join(map(str,m["books"])))

def show_cross(rows):
    st.subheader("Cross-exchange comparisons")
    if not rows:st.caption("No matched pair fell below the combined-cost threshold.")
    for x in rows[:20]:
        with st.container(border=True):
            st.caption(plain(x["label"]))
            st.text(plain(x["title"]))
            st.write(f"**${x['cost']:.3f} combined** per paired contract · {x['quantity']} contracts")
            st.caption("This is not a guaranteed fill or settlement.")

def add_rows(rows):
    current={x["id"]:x for x in st.session_state.get("board",[])}
    merged={**current,**{x["id"]:x for x in rows}}
    if len(merged)>350:raise ValueError("This session can hold up to 350 board rows.")
    st.session_state.board=list(merged.values())

def screenshot(blob):
    if len(blob)>10_000_000:raise ValueError("Use a PNG or JPEG below 10 MB.")
    try:
        with Image.open(BytesIO(blob)) as src:
            if src.format not in ("PNG","JPEG") or src.width*src.height>20_000_000:
                raise ValueError("Use a PNG or JPEG below 20 megapixels.")
            picture=ImageOps.exif_transpose(src).convert("RGB")
            picture.thumbnail((1600,2400))
            reply=BytesIO();picture.save(reply,format="PNG")
            return reply.getvalue()
    except (OSError,UnidentifiedImageError,Image.DecompressionBombError):
        raise ValueError("Could not open this image.") from None

def extract_text(png):
    exe=shutil.which("tesseract")
    if not exe:raise ValueError("OCR is optional. Enter the lines below or install local Tesseract.")
    try:
        r=subprocess.run([exe,"stdin","stdout","--psm","6"],input=png,capture_output=True,timeout=12,check=False)
    except (OSError,subprocess.TimeoutExpired):raise ValueError("OCR did not finish. You can still enter lines manually.") from None
    if r.returncode:raise ValueError("OCR could not read this screenshot. Enter the lines manually.")
    return r.stdout.decode("utf-8",errors="replace").strip()[:6000]

def uploads():
    with st.expander("Screenshot / CSV uploader",expanded=False):
        st.caption("Files stay in this session. Confirm what’s on the board before rescanning.")
        ready=st.file_uploader("Board CSV or screenshot",type=["csv","png","jpg","jpeg"],key="board_upload")
        if ready is not None:
            raw=ready.getvalue()
            if ready.name.lower().endswith(".csv"):
                try:
                    pending=parse_csv(raw)
                    st.caption(f"{len(pending)} valid board rows. Import to use them on the next scan.")
                    if st.button("Import CSV lines",key="import_csv",use_container_width=True):
                        add_rows(pending)
                        st.success(f"Imported {len(pending)} rows. Run a live scan when ready.")
                except ValueError as exc:st.error(str(exc))
            else:
                try:
                    png=screenshot(raw)
                    st.image(png,caption="Board screenshot",use_container_width=True)
                    if st.button("Read screenshot text",key="ocr",use_container_width=True):
                        key=hashlib.sha256(raw).hexdigest()
                        st.session_state.ocr_result=(key,extract_text(png))
                    recent=st.session_state.get("ocr_result")
                    if recent and recent[0]==hashlib.sha256(raw).hexdigest():
                        st.caption("OCR is a reference, not a verified board. Review and enter the line below.")
                        st.code(recent[1] or "No text detected.",language=None)
                except ValueError as exc:st.error(str(exc))
        with st.form("manual_line",clear_on_submit=True):
            st.markdown("**Confirm one line**")
            provider=st.selectbox("Platform",PLATFORMS)
            sport=st.selectbox("Sport",("NBA","NHL","NFL","EPL","TENNIS","MMA"),key="manual_sport")
            player=st.text_input("Player")
            stat=st.text_input("Stat",placeholder="Points")
            line=st.text_input("Line",placeholder="22.5")
            side=st.radio("Side",("OVER","UNDER"),horizontal=True)
            kind=st.selectbox("Line type",("standard","promo","demon","goblin"))
            evid=st.text_input("Odds API event ID",help="Use the provider event ID, or enter the matchup and start time below.")
            home=st.text_input("Home team (optional)")
            away=st.text_input("Away team (optional)")
            start=st.text_input("Start time, with timezone (optional)",placeholder="2026-12-15T20:00:00-05:00")
            if st.form_submit_button("Add confirmed line",use_container_width=True):
                try:
                    row={"platform":provider,"sport":sport,"player":player,"stat":stat,"line":line,"side":side,"kind":kind,
                         "event_id":evid,"home_team":home,"away_team":away,"commence_time":start}
                    add_rows(validate_rows([row]));st.success("Line added. Run a live scan to price it.")
                except ValueError as exc:st.error(str(exc))
        board=st.session_state.get("board",[])
        if board:
            st.caption(f"{len(board)} lines ready for the next scan.")
            if st.button("Clear session board",use_container_width=True):st.session_state.board=[];st.rerun()
    with st.expander("Verified payout schedule"):
        st.caption("Upload the venue’s confirmed gross payouts as payouts.json, or place that file beside app.py. Screenshots supply lines, not payout terms.")
        src=st.file_uploader("Payout schedule JSON",type=["json"],key="payout_upload")
        if src is not None:
            try:
                data=parse_payouts(src.getvalue())
                st.session_state.payout_override=data
                st.success("Payout format accepted. Confirm it matches the current operator terms.")
            except ValueError as exc:
                st.session_state.pop("payout_override",None);st.error(str(exc))
        else:st.session_state.pop("payout_override",None)

def show_slips(slips,edge):
    labels=("5-Pick Flex","6-Pick Flex","2-Pick Promo Power")
    name=st.radio("Slip format",labels,horizontal=False)
    def match(s):
        n=len(s.get("picks",[]));label=s.get("structure","").lower()
        if name.startswith("2-"):return n==2 and "power" in label and any(x.get("kind")=="promo" for x in s["picks"])
        return n==int(name[0]) and "flex" in label
    candidates=sorted((s for s in slips if match(s) and s["edge"]>=edge),key=lambda x:-x["edge"])
    if not candidates:st.info("No slips passed for this format. A matched board and verified payouts are required.")
    for s in candidates[:5]:
        with st.container(border=True):
            st.caption(plain(s["platform"])+"  /  "+plain(name))
            a,b=st.columns(2)
            a.metric("Modeled EV",fmt_percent(s["edge"],True));b.metric("Full sweep",fmt_percent(s["fair"]))
            for p in s["picks"]:
                st.text(f"{p['player']} · {p['side']} {p['line']} {p['stat']}")
            st.caption(f"At scan: {s['units']:.3f}u raw sizing · ${s.get('stake_usd',0):,.2f} rounded budget")

root=Path(os.getenv("SYNDICATE_DATA_DIR") or (ROOT if (ROOT/"syndicate_ledger.csv").is_file() else ROOT/"live_run"))
key=odds_key(secret,os.getenv,config.ODDS_API_KEY)
with st.container(border=True):
    st.caption("SCAN CONTROLS")
    first,second=st.columns(2)
    bankroll=first.number_input("Bankroll ($)",min_value=100.0,max_value=1_000_000.0,value=5000.0,step=100.0)
    state=second.selectbox("State",("New Jersey","Louisiana","All States"),index=2)
    min_edge=st.slider("Minimum take edge (pp)",min_value=1.5,max_value=5.,value=3.5,step=.1)
    run=st.button("RUN LIVE MARKET SCAN",type="primary",use_container_width=True,key="run_scan")
    st.caption(f"{state} · research context only. This app does not check eligibility or place orders.")
    if not key:st.caption("Set ODDS_API_KEY for sharp consensus. Public cross-exchange comparison still works.")
if run:
    try:
        with st.spinner("Checking sportsbook lines, order books and the selected board…"):
            st.session_state.latest=run_dashboard_scan(root,bankroll,min_edge/100,key,
                st.session_state.get("board",[]),st.session_state.get("payout_override"))
        st.success("Live scan saved.")
    except (RuntimeError,ValueError) as exc:st.error(str(exc))

view_mode=st.checkbox("Preview with demo data",value=False,help="Synthetic examples, kept separate from live data and grading.")
live=st.session_state.get("latest") or read_snapshot(root)
snapshot=read_snapshot(ROOT/"demo","fixture") if view_mode else live
if snapshot:
    try:
        stamp=datetime.fromisoformat(snapshot["updated_at"])
        age=(datetime.now(stamp.tzinfo)-stamp).total_seconds()
        time_label=stamp.astimezone(config.EASTERN).strftime("%b %d, %I:%M %p ET")
        st.caption(f"{'DEMO • Synthetic' if view_mode else 'LIVE SNAPSHOT' if age<900 else 'SAVED SNAPSHOT • refresh before use'} · {time_label}")
    except (ValueError,KeyError,TypeError):st.caption("Snapshot timestamp unavailable.")
    if snapshot.get("shield"):st.warning("Drawdown shield active: sizing is halved and take-edge minimum raised by 1 pp.")
elif not view_mode:st.info("No live snapshot yet. Run a scan to load current quotes.")

ex,dfs_tab,ledger_tab=st.tabs(TABS)
edge=min_edge/100+(.01 if snapshot.get("shield") else 0.)
with ex:
    st.subheader("Kalshi & Polymarket")
    st.caption("Edges reflect fees at the scan price. Resting limits are estimates, not orders.")
    show_cards(snapshot.get("markets",[]),edge,bankroll,snapshot.get("shield",False))
    show_cross(snapshot.get("cross",[]))
    with st.expander("Data and coverage"):
        notes=snapshot.get("notes",[])
        if not notes:st.caption("Coverage appears here after a run.")
        for line in notes:st.text(plain(line))
with dfs_tab:
    st.subheader("Parlay & Flex Slip Builder")
    uploads()
    show_slips(snapshot.get("slips",[]),edge)
with ledger_tab:
    st.subheader("Live ROI & Verified Ledger")
    st.caption("Results are for tracked model recommendations, not real-money account returns. Unresolved or unverified outcomes stay pending.")
    if st.button("Auto-Grade Yesterday",use_container_width=True,key="grade_yesterday",disabled=view_mode):
        try:
            with st.spinner("Checking supported exchange and NBA outcomes…"):
                result=grade_yesterday(root)
            st.success(f"{result['day']}: {result['updated']} newly graded entries.")
        except RuntimeError as exc:st.error(str(exc))
    ledger=(ROOT/"demo" if view_mode else root)/"syndicate_ledger.csv"
    rows=ledger_rows(ledger)
    mode="fixture" if view_mode else "live"
    summary=audit(rows,mode)
    overall=summary.get("results",{}).get("ALL",{})
    a,b,c=st.columns(3)
    a.metric("Net units","—" if not overall else f"{overall['net_units']:+.2f}u")
    b.metric("Win %",fmt_percent(None if overall.get("win_pct") is None else overall["win_pct"]/100))
    c.metric("ROI",fmt_percent(None if overall.get("roi_pct") is None else overall["roi_pct"]/100,True))
    st.caption(f"{summary.get('settled',0)} graded · {sum(r.get('mode')==mode and not r.get('result') for r in rows)} pending")
    for p,m in summary.get("results",{}).items():
        if p!="ALL":
            with st.container(border=True):
                st.write(f"**{p}** · {m['net_units']:+.2f}u · ROI {fmt_percent(None if m['roi_pct'] is None else m['roi_pct']/100,True)}")
                st.caption(f"Win rate {fmt_percent(None if m['win_pct'] is None else m['win_pct']/100)}")
    with st.expander("Recent ledger entries"):
        recent=[r for r in rows if r.get("mode")==mode][-20:]
        if not recent:st.caption("No ledger entries for this mode.")
        for r in reversed(recent):
            st.caption(f"{r['date']} · {r['platform']} · {r.get('result') or 'Pending'}")
            st.text(plain(r["selection"]))
