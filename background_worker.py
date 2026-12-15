"""Bounded scheduled research. No order entry, account access or simulated live prices."""
import argparse
import csv
from datetime import datetime,timedelta
from io import StringIO
import json
import os
from pathlib import Path
from statistics import median
from threading import Lock
from urllib.parse import urlsplit

import requests

from always_on_logic import (SPORTS,VENUES,read_json,write_json,memory_from_ledger,adjust_verified,active_picks,
                            fresh,public_pick,ticket_for_venue,small_budget,discord_valid,alert_key,display_price,und_price_key)
from auto_grader import grade,audit
from config import EASTERN,ODDS
from dfs_board_fetcher import load_csv
from health_check import get_json
from ledger_and_grading import log
from live_odds import instant,league_same
from research_engine import scan
from risk_manager import ledger_rows
from sharp_research import PROP_MARKETS

ROOT=Path(__file__).resolve().parent

class LimitReached(OSError):pass

class Budget:
    """Only the paid odds API is metered. Catalog refreshes are free."""
    def __init__(self,request=get_json,max_calls=9,reserve=100):
        self.request=request; self.left=int(max_calls);self.reserve=int(reserve)
        self.provider_left=None;self.used=0;self.skipped=0;self.mutex=Lock()
    def __call__(self,url,**params):
        q=urlsplit(url);target=urlsplit(ODDS)
        paid_host=(q.scheme,q.netloc)==(target.scheme,target.netloc)
        if not paid_host:return self.request(url,**params)
        catalog=q.path.rstrip("/")==target.path.rstrip("/")+"/sports"
        cost=0 if catalog else max(1,len(str(params.get("markets","h2h")).split(",")))
        with self.mutex:
            if cost and (self.left<cost or (self.provider_left is not None and self.provider_left-cost<self.reserve)):
                self.skipped+=1;raise LimitReached("scan budget")
            self.left-=cost;self.used+=cost
            if cost and self.provider_left is not None:self.provider_left-=cost
        data,h=self.request(url,**params)
        try:
            reported=int(h["x-requests-remaining"])
            with self.mutex:
                if catalog:self.provider_left=reported
                elif self.provider_left is None:self.provider_left=reported
                else:self.provider_left=min(self.provider_left,reported)
        except (KeyError,TypeError,ValueError):pass
        return data,h

def get_authorized_feed(location):
    parts=urlsplit(location)
    if parts.scheme!="https" or parts.hostname not in ("underdogfantasy.com","www.underdogfantasy.com","api.underdogfantasy.com") or parts.username or parts.password:
        raise ValueError("Underdog feed must be an authorized HTTPS provider endpoint.")
    # Do not follow login redirects or impersonate the app.
    r=requests.get(location,timeout=8,stream=True,allow_redirects=False,headers={"Accept":"application/json","User-Agent":"OmniResearch/2"})
    with r:
        if r.status_code!=200:raise ValueError("Authorized Underdog feed did not return a current snapshot.")
        b=bytearray()
        for chunk in r.iter_content(65536):
            b.extend(chunk)
            if len(b)>1_000_000:raise ValueError("Feed too large.")
        x=json.loads(b)
        if not isinstance(x,dict):raise ValueError("Expected an authorized board-and-ticket snapshot.")
        return x

def input_board(now,board_path=None,tickets_path=None,feed_url=None,extra=()):
    raw=[]
    if board_path and Path(board_path).is_file():
        try:raw=load_csv(Path(board_path))
        except (OSError,ValueError,csv.Error):raw=[]
    supplied=read_json(tickets_path,[]) if tickets_path else []
    notes=[]
    if not isinstance(supplied,list):supplied=[]
    if feed_url:
        try:
            data=get_authorized_feed(feed_url)
            raw+=data.get("board",[]) if isinstance(data.get("board"),list) else []
            supplied+=data.get("tickets",[]) if isinstance(data.get("tickets"),list) else []
        except (OSError,ValueError,TypeError):
            notes.append("Underdog’s authorized feed did not return a current board.")
    out=[]
    for r in [*raw,*extra][:400]:
        try:
            if str(r.get("platform","")).casefold()!="underdog" or not fresh(r.get("quote_at"),now,12):continue
            if not str(r.get("id","")).strip() or not str(r.get("event_id","")).strip():continue
            if not all(str(r.get(x,"")).strip() for x in ("player","odds_market","side","line")):continue
            if not 0<=float(r["line"])<=2000:continue
            out.append({**r,"platform":"Underdog","side":str(r["side"]).upper()})
        except (TypeError,AttributeError,ValueError):continue
    if not out:notes.append("No current authorized Underdog board; Underdog picks are unavailable.")
    return out,supplied,notes

def quotes_for(picks,events,now,request,scan_exchanges=None,floor=.015):
    from live_exchange import scan as exchange_scan
    ex=scan_exchanges or exchange_scan
    ids={x["event_id"] for x in picks if x["kind"]=="winner"  }
    matches=[e for e in events if e.get("id") in ids]
    if not matches:return [],[]
    venue_lines=[]
    try:
        k,poly,_,notes=ex(now,matches,{"kalshi":{},"polymarket":{}},600,floor,request)
        for p in picks:
            if p.get("event_id") not in ids or p.get("kind")!="winner":continue
            expected=p["pick"].removesuffix(" to win")
            for q in k+poly:
                match=q.get("model_outcome")
                if p["event_id"]!=q.get("model_event_id") or not match or q.get("warning"):continue
                if not league_same(expected,match,p["sport_key"]):continue
                venue=q["platform"];cost=q.get("all_in")
                if venue not in ("Kalshi","Polymarket") or cost is None or not 0<cost<1 or q.get("quantity",0)<1:continue
                cost=float(cost)
                item={**p,"id":p["id"]+"@"+venue+"-"+str(q.get("discovery_id") or q["id"]),
                      "verified_venue":venue,"instrument_id":str(q.get("discovery_id") or q["id"])+":"+str(q.get("side")),
                      "quote_at":now.isoformat(timespec="seconds"),"exchange_contract":str(q.get("condition_id") or q.get("discovery_id") or q["id"]),
                      "exchange_side":q.get("side"),"exchange_token":q["id"] if venue=="Polymarket" else None,
                      "price":{"book":venue,"price":None,"display_price":f"{cost*100:.1f}¢ with fees","break_even":cost,
                               "all_in":cost,"url":"https://kalshi.com/" if venue=="Kalshi" else "https://polymarket.com/"}}
                item["facts"]=[*p["facts"],f"{venue} showed a matching game-winner price at the checked order size, with fees included. Prices and availability can change."]
                venue_lines.append(item)
        return venue_lines,notes
    except (OSError,ValueError,KeyError,TypeError):
        return [],["Current Kalshi or Polymarket prices could not be confirmed."]

def underdog_candidates(picks,board,tickets,now):
    by_pick={}
    for p in picks:
        if p.get("kind")!="prop" or not p.get("player") or p.get("blowout_risk"):continue
        if p.get("sport")=="NBA" and not p.get("spread_checked",False):continue
        try:
            key=und_price_key({"event_id":p["event_id"],"player":p["player"],"line":p["line"],"side":p["direction"],"odds_market":p["market"]})
        except (KeyError,TypeError,ValueError):continue
        by_pick[key]=p
    price_rows={}
    for r in board:
        try:
            if (k:=und_price_key(r)) not in by_pick:continue
            price_rows[r["id"]]=(r,by_pick[k])
        except (KeyError,ValueError,TypeError):continue
    native=[]; picks_out=[]
    for item in tickets[:120]:
        try:
            if item.get("platform")!="Underdog" or item.get("format")!="all_win" or not fresh(item.get("quote_at"),now,12):continue
            ids=item.get("leg_ids")
            if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or not 2<=len(ids)<=5 or len(set(ids))!=len(ids) or not set(ids)<=set(price_rows):continue
            g=float(item.get("gross_multiplier"))
            if not 1<g<=200:continue
            entries=[price_rows[i] for i in ids]
            if len({p["event_id"] for _,p in entries})!=len(ids):continue
            # A cautious screening estimate, not a prediction of a joint outcome. Require a positive margin even on the conservative bound.
            lower=max(0.,sum(min(p["support"],median(b["fair"] for b in p["books"]))-.02 for _,p in entries)-(len(ids)-1))
            if lower*g<1.025:continue
            implied_leg=(1/g)**(1/len(ids))
            if not all(p["support"]-implied_leg>=.015 for _,p in entries):continue
            out_ids=[]
            for row,p in entries:
                identifier=p["id"]+"@Underdog-"+row["id"]+"-"+str(item.get("id") or "+".join(ids))
                out_ids.append(identifier)
                copy={**p,"id":identifier,"verified_venue":"Underdog","quote_at":min([row["quote_at"],item["quote_at"]],key=instant),
                      "instrument_id":row["id"],"slip_only":True,
                      "price":{"book":"Underdog","display_price":f"{row['side'].title()} {float(row['line']):g}","break_even":implied_leg,
                               "price":None,"url":"https://underdogfantasy.com/"},
                      "facts":[*p["facts"],f"An authorized all-win Underdog ticket listed {g:g}× gross payout for these exact legs. This player line is not a straight bet."]}
                picks_out.append(copy)
            native.append({"venue":"Underdog","ids":out_ids,"gross":f"{g:g}× gross","quote_at":item["quote_at"]})
        except (ValueError,TypeError,KeyError,AttributeError):continue
    if not native:
        return [],[]
    return picks_out,native

def mark_moves(picks,state,now):
    next_state={k:v for k,v in state.items() if isinstance(v,dict) and fresh(v.get("time"),now,160)}
    for p in picks:
        k=p.get("instrument_id","")
        ident=f"{p.get('verified_venue')}:{p.get('event_id')}:{k}"
        fair=median(b["fair"] for b in p.get("books",[]))
        cost=p["price"]["break_even"]
        before=state.get(ident,{})
        try:
            since=(now-instant(before["time"])).total_seconds()
            p["line_moved"]=bool(3*60<=since<=60*60 and fair-before["books"]>=.025 and abs(cost-before["cost"])<=.003 and p["support"]-cost>=.02)
        except (KeyError,TypeError,ValueError):p["line_moved"]=False
        if p["line_moved"]:p["facts"].append("In two time-stamped checks, sportsbook support moved while this app’s quoted price stayed about the same. Recheck it before using the number.")
        next_state[ident]={"time":now.isoformat(timespec="seconds"),"books":fair,"cost":cost}
    return next_state

def send_alerts(picks,prior,now,webhook,post=requests.post):
    prior={k:v for k,v in prior.items() if fresh(v,now,3*24*60)}
    if not webhook or not discord_valid(webhook):return prior,0
    sent=0
    for p in picks:
        if sent>=4:break
        if not p.get("verified_venue") or not fresh(p.get("quote_at"),now,15) or not (t:=instant(p.get("start"))) or t<=now:continue
        high=float(p.get("confidence",0.))>=9.
        moved=p.get("line_moved") is True
        if not high and not moved:continue
        flags=["confidence"] if high else []
        if moved:flags.append("line move")
        new=[kind for kind in flags if alert_key(p,kind) not in prior]
        if not new:continue
        reason="Strong research" if high else "Price hasn't followed verified line movement"
        text=f"{reason}: {p['pick']} at {p['verified_venue']} ({display_price(p)}). {p['confidence']:.1f}/10. Check the current price; no bet was placed."
        try:
            r=post(webhook,json={"content":text[:400],"allowed_mentions":{"parse":[]}},timeout=8,allow_redirects=False)
            if 200<=r.status_code<300:
                for kind in flags:prior[alert_key(p,kind)]=now.isoformat(timespec="seconds")
                sent+=1
        except (OSError,ValueError):continue
    return prior,sent

def grade_open(ledger,now):
    oldest=(now.date()-timedelta(days=7)).isoformat()
    days=sorted({r["date"] for r in ledger_rows(ledger) if r.get("entry_structure")=="Verified venue pick"
                 and not r.get("result") and oldest<=r.get("date","")<=now.date().isoformat()})
    return sum(grade(ledger,d,live=True,graded_day=now.date().isoformat()) for d in days)

def ledger_items(picks,bankroll):
    output=[]
    for p in picks:
        if p.get("slip_only") or p["verified_venue"] not in ("Kalshi","Polymarket"):continue
        risk=small_budget(bankroll,.005)
        if risk<=0:continue
        entry={"type":"worker_research","kind":p["kind"],"sport_key":p["sport_key"],"espn_id":p["espn_id"],
               "espn_event":p["espn_event"],"team_id":p["team_id"],"market":p.get("market"),"line":p.get("line"),
               "direction":p.get("direction"),"player":p.get("player"),"player_id":p.get("player_id"),
               "start":p["start"],"angles":p.get("angles",[]),"all_in":p["price"]["break_even"],
               "venue":p["verified_venue"],"contract":p["exchange_contract"],"side":p["exchange_side"],"token":p.get("exchange_token")}
        output.append(dict(platform=p["verified_venue"],sport=p["sport"],entry_structure="Verified venue pick",selection=p["pick"],
                           entry_price_or_mult=round(entry["all_in"],6),units=risk/(bankroll/100),stake_usd=risk,meta=entry))
    return output

def run_worker(base,now=None,sport="All",venue="All",bankroll=5000.,board_path=None,tickets_path=None,feed_url=None,
               extra=(),alert_hook="",quiet=True,max_calls=9,reserve=100,scan_fn=scan,request=get_json,
               price_fn=quotes_for,post=requests.post,grade_fn=grade_open):
    now=(now or datetime.now(EASTERN)).astimezone(EASTERN)
    base=Path(base);base.mkdir(parents=True,exist_ok=True)
    lock=base/".worker-lock"
    try:lock.mkdir()
    except FileExistsError:
        # A timed-out local subprocess may have been killed before it could release its lock.
        try:
            pid=int((lock/"pid").read_text())
            if pid<=1 or lock.is_symlink():raise ValueError()
            os.kill(pid,0)
        except ProcessLookupError:
            try:
                (lock/"pid").unlink()
                lock.rmdir()
                lock.mkdir()
            except OSError:raise RuntimeError("Another scan is already running.") from None
        except (OSError,ValueError):
            raise RuntimeError("Another scan is already running.") from None
        else:raise RuntimeError("Another scan is already running.") from None
    try:
        (lock/"pid").write_text(str(os.getpid()),encoding="ascii")
        ledger=base/"syndicate_ledger.csv";graded=grade_fn(ledger,now)
        memory=memory_from_ledger(ledger_rows(ledger),now)
        write_json(base/"model_memory.json",memory)
        board,terms,coverage=input_board(now,board_path,tickets_path,feed_url,extra)
        limiter=Budget(request,max_calls,reserve)
        name={"All":"All Sports","Tennis":"Tennis (ATP & WTA)"}.get(sport,sport)
        result=scan_fn(now,name,"auto",bankroll,.015,board,bool(board),request=limiter,worker=True,require_board=True)
        picks,venue_notes=price_fn(result["picks"],result.pop("_matched_events",[]),now,limiter)
        ud,native=underdog_candidates(result["picks"],board,terms,now)
        picks+=ud
        price_state=mark_moves(picks,read_json(base/"line_history.json"),now)
        write_json(base/"line_history.json",price_state)
        verified=adjust_verified(picks,memory)
        # In a parlay every exact ID must survive today's and the learning checks.
        native=[x for x in native if set(x["ids"])<=set(p["id"] for p in verified)]
        for p in verified:p["budget_usd"]=small_budget(bankroll,.0025 if p.get("slip_only") else .005)
        added=log(ledger,ledger_items(verified,bankroll),"live",now)
        records=[x for x in ledger_rows(ledger) if x.get("entry_structure")=="Verified venue pick"]
        performance=audit(records,"live")
        performance["pending"]=sum(not x["result"] for x in records)
        settled=[x for x in records if x.get("result") in ("W","L","P") and x.get("profit_units") not in (None,"") and float(x["units"])>0]
        performance["paper_profit_usd"]=round(sum(float(x["profit_units"])*float(x["stake_usd"])/float(x["units"]) for x in settled),2)
        previous_digest=read_json(base/"alert_state.json")
        sent=0
        if not quiet:
            previous_digest,sent=send_alerts(verified,previous_digest,now,alert_hook,post)
            write_json(base/"alert_state.json",previous_digest)
        missing=any("No sportsbook key" in x for x in result.get("notes",[]))
        limited=bool(limiter.skipped)
        payload={"schema":3,"status":"no_key" if missing else "ok","scan_at":now.isoformat(timespec="seconds"),
                 "completed_at":datetime.now(EASTERN).isoformat(timespec="seconds"),"worker":"scheduled" if os.getenv("GITHUB_ACTIONS")=="true" else "manual",
                 "sports_filter":sport,"app_filter":venue,"picks":[public_pick(p) for p in verified],"native_tickets":native,
                 "parlay":ticket_for_venue(verified,native,bankroll,venue,sport),"stats":{"games":result.get("events",0),
                 "checked_before_price":len(result.get("picks",[])),"recorded":added,"graded":graded,"alerts":sent,"coverage_limited":limited},
                 "notes":[*coverage,*result.get("notes",[]),*venue_notes]+(["Some paid feed calls were skipped to protect the monthly limit."] if limited else []),
                 "rejected":result.get("rejected",[]),"learning":memory,"performance":performance}
        write_json(base/"latest_picks.json",payload)
        print(json.dumps({k:payload[k] for k in ("status","scan_at","stats")},ensure_ascii=False))
        return payload
    finally:
        (lock/"pid").unlink(missing_ok=True)
        lock.rmdir()

def main():
    p=argparse.ArgumentParser(description="Run a read-only background check and update the game card.")
    p.add_argument("--output",type=Path,default=Path(os.getenv("SCANNER_DATA_DIR","worker_data")))
    p.add_argument("--sport",choices=SPORTS,default="All");p.add_argument("--app",choices=("All",*VENUES),default="All")
    p.add_argument("--bankroll",type=float,default=5000.)
    p.add_argument("--board",default=os.getenv("UNDERDOG_BOARD_PATH"));p.add_argument("--tickets",default=os.getenv("UNDERDOG_TICKETS_PATH"))
    p.add_argument("--send-alerts",action="store_true")
    p.add_argument("--min-remaining",type=int,default=int(os.getenv("ODDS_MIN_REMAINING","100")))
    p.add_argument("--credits-per-scan",type=int,default=int(os.getenv("ODDS_CREDITS_PER_RUN","9")))
    a=p.parse_args()
    if not 100<=a.bankroll<=1_000_000 or not 0<=a.min_remaining<=1_000_000 or not 0<=a.credits_per_scan<=100:
        p.error("Use a valid budget and call limit.")
    run_worker(a.output,sport=a.sport,venue=a.app,bankroll=a.bankroll,board_path=a.board,tickets_path=a.tickets,
               feed_url=os.getenv("UNDERDOG_FEED_URL"),alert_hook=os.getenv("DISCORD_WEBHOOK_URL",""),quiet=not a.send_alerts,
               max_calls=a.credits_per_scan,reserve=a.min_remaining)
if __name__=="__main__":main()
