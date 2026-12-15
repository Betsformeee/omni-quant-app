"""Reviewed CSV and screenshot entry. Images are processed locally."""
from io import BytesIO
import hashlib
import shutil
import subprocess
import streamlit as st
from PIL import Image, ImageOps, UnidentifiedImageError
from dashboard_helpers import PLATFORMS, parse_csv, validate_rows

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
    if not exe:raise ValueError("Text reading is optional. Enter the lines below or install local Tesseract.")
    try:
        r=subprocess.run([exe,"stdin","stdout","--psm","6"],input=png,capture_output=True,timeout=12,check=False)
    except (OSError,subprocess.TimeoutExpired):raise ValueError("Reading the screenshot timed out. You can still enter lines manually.") from None
    if r.returncode:raise ValueError("The screenshot could not be read. Enter the lines manually.")
    return r.stdout.decode("utf-8",errors="replace").strip()[:6000]

def uploads():
    with st.expander("Screenshot / CSV uploader",expanded=False):
        st.caption("An upload gives us lines to check. It does not prove a price, payout, or player’s status.")
        ready=st.file_uploader("Board CSV or screenshot",type=["csv","png","jpg","jpeg"],key="board_upload")
        if ready is not None:
            raw=ready.getvalue()
            if ready.name.lower().endswith(".csv"):
                try:
                    pending=parse_csv(raw)
                    st.caption(f"{len(pending)} valid board rows. Import to use them on the next scan.")
                    if st.button("Import CSV lines",key="import_csv",width="stretch"):
                        add_rows(pending)
                        st.success(f"Imported {len(pending)} rows. Run a live scan when ready.")
                except ValueError as exc:st.error(str(exc))
            else:
                try:
                    png=screenshot(raw)
                    st.image(png,caption="Board screenshot",width="stretch")
                    if st.button("Read screenshot text",key="ocr",width="stretch"):
                        key=hashlib.sha256(raw).hexdigest()
                        st.session_state.ocr_result=(key,extract_text(png))
                    recent=st.session_state.get("ocr_result")
                    if recent and recent[0]==hashlib.sha256(raw).hexdigest():
                        st.caption("Screenshot text is a reference, not a checked board. Review and enter the line below.")
                        st.code(recent[1] or "No text detected.",language=None)
                except ValueError as exc:st.error(str(exc))
        with st.form("manual_line",clear_on_submit=True):
            st.markdown("**Confirm one line**")
            provider=st.selectbox("Platform",PLATFORMS)
            sport=st.selectbox("Sport",("NBA","NHL","NFL","MLB","Soccer","Tennis","MMA"),key="manual_sport")
            player=st.text_input("Player")
            stat=st.text_input("Stat",placeholder="Points")
            line=st.text_input("Line",placeholder="22.5")
            side=st.radio("Side",("OVER","UNDER"),horizontal=True)
            kind=st.selectbox("Line type",("standard","promo","demon","goblin"))
            evid=st.text_input("Match ID",help="Use the matchup’s ID from your feed.")
            board_id=st.text_input("Line ID",help="Use the exact line ID from the ticket quote.")
            market=st.text_input("Stat type ID",placeholder="player_points")
            quoted=st.text_input("Time the line was quoted",placeholder="2026-12-15T19:20:00-05:00")
            home=st.text_input("Home team (optional)")
            away=st.text_input("Away team (optional)")
            start=st.text_input("Start time, with timezone (optional)",placeholder="2026-12-15T20:00:00-05:00")
            if st.form_submit_button("Add confirmed line",width="stretch"):
                try:
                    row={"platform":provider,"sport":sport,"player":player,"stat":stat,"line":line,"side":side,"kind":kind,
                         "event_id":evid,"home_team":home,"away_team":away,"commence_time":start,"id":board_id,"odds_market":market,"quote_at":quoted}
                    add_rows(validate_rows([row]));st.success("Line added. Run a live scan to price it.")
                except ValueError as exc:st.error(str(exc))
        board=st.session_state.get("board",[])
        if board:
            st.caption(f"{len(board)} lines ready for the next scan.")
            if st.button("Clear session board",width="stretch"):st.session_state.board=[];st.rerun()

