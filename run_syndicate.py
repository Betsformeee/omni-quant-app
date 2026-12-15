import argparse,csv,json,time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import alert_bot
import cross_exchange_arb
import dfs_board_fetcher as dfs
import health_check
import kalshi_scanner
import polymarket_scanner
import newsletter_builder
from config import *
from correlation_and_slip_builder import FIXTURE_FORMATS,build,simulate
from ledger_and_grading import log
from risk_manager import load
from steam_and_bump_detector import score
from live_odds import load_events,grade_props
import live_exchange
from stealth_account_protector import round_budget,concentration

def market_fixture(quantity,floor):
    shared={"fair_yes":.58,"event_key":"fixture:event:yes","rules_key":"fixture:identical"}
    mk={"ticker":"SIM-KALSHI","title":"Sample championship event outcome","rules_primary":"An official league result determines the winner."}
    k=kalshi_scanner.evaluate(mk,{"orderbook_fp":{"yes_dollars":[[".45","1200"]],
        "no_dollars":[[".52","1500"]]}},{**shared,"taker_rate":.07,"maker_rate":.0175},quantity,floor)
    pm={"question":mk["title"],"description":mk["rules_primary"],"conditionId":"SIM-POLY"}
    poly=polymarket_scanner.evaluate(pm,{"bids":[{"price":".42","size":"1250"}],
        "asks":[{"price":".46","size":"1250"},{"price":".48","size":"2000"}]},"SIM-POLY-NO","NO",
        {**shared,"fee_usd_per_share":.005,"maker_fee_usd_per_share":0.},quantity)
    return k,[poly] if poly else []

def read_models(path):
    models={"kalshi":{},"polymarket":{}}
    if path and path.exists():
        with path.open(newline="",encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                k=r["platform"].lower()
                if k not in models or not 0<float(r["fair_yes"])<1:continue
                for v in ("taker_rate","maker_rate","fee_usd_per_share","maker_fee_usd_per_share"):
                    if r.get(v) and not 0<=float(r[v])<=1:raise ValueError("invalid modeled fee")
                models[k][r["id"]]=r
    return models

def run(a, now=None, emit=True):
    now=now or datetime.now(EASTERN);day=now.date().isoformat();mode="live" if a.live else "fixture"
    base=a.output if a.live else a.output/"demo"
    base.mkdir(parents=True,exist_ok=True)
    lock=base/".run.lock"
    try: lock.mkdir()
    except FileExistsError: raise RuntimeError(f"Another run is active, or remove stale lock after checking: {lock}")
    try: return run_locked(a,now,day,mode,base,emit)
    finally: lock.rmdir()

def run_locked(a,now,day,mode,base,emit):
    ledger=base/"syndicate_ledger.csv";risk=load(ledger,day,bankroll=a.bankroll,min_edge=a.edge_floor);notes=[]
    status=health_check.run(a.live,a.prizepicks)
    if a.live:
        notes.extend(f"{name}: {value}" for name,value in status.items())
        models=read_models(a.market_models)
        def safe(label,fn,fallback):
            try:return fn()
            except (OSError,KeyError,ValueError,TypeError) as exc:
                notes.append(f"{label} unavailable: {type(exc).__name__}")
                return fallback
        events,odds_notes=load_events(now);notes.extend(odds_notes)
        k,p,direct,scan_notes=safe("Public exchange scan",lambda:live_exchange.scan(now,events,models,a.quantity,risk.floor),([],[],[],[]))
        notes.extend(scan_notes)
        # Explicit reviewed mappings still work for contracts outside bounded discovery.
        for v,scanner,existing in (("kalshi",kalshi_scanner,k),("polymarket",polymarket_scanner,p)):
            seen={line.get("discovery_id") for line in existing}
            extra={key:model for key,model in models[v].items() if key not in seen}
            if extra:existing.extend(safe(v+" explicitly mapped contracts",lambda:scanner.live(extra,a.quantity,risk.floor),[]))
        manual=dfs.load_csv(a.dfs_models)
        rows=[{**x,"platform":"Underdog"} for x in dfs.load_csv(a.underdog)]
        manual_pp={x["id"]:x for x in manual if x.get("platform")=="PrizePicks"}
        if a.prizepicks:
            feed=safe("PrizePicks",lambda:dfs.enrich(dfs.live_prizepicks(),manual),[])
            manual_pp.update({x["id"]:x for x in feed})
        rows+=list(manual_pp.values())
        rows,prop_hits=safe("DFS sharp prop comparison",lambda:grade_props(rows,events), (rows,0))
        notes.append(f"Matched {prop_hits} DFS side/line(s) to two or more books.")
        if not a.underdog.exists():notes.append("Underdog board not supplied.")
        formats=json.loads(a.payouts.read_text(encoding="utf-8")) if a.payouts and a.payouts.exists() else {}
        if not formats:notes.append("No verified payout tables supplied; DFS slip grading is disabled for new entries.")
        if not rows:notes.append("No live DFS lines available. Synthetic fixtures are never mixed into this run.")
    else:
        k,p=market_fixture(a.quantity,risk.floor)
        rows=dfs.fixture();formats=FIXTURE_FORMATS;direct=[]
    arb=direct+cross_exchange_arb.candidates([m for m in k if "discovery_id" not in m],[m for m in p if "discovery_id" not in m])
    legs=simulate([score(r) for r in rows],seed=a.seed)
    slips=build(legs,risk,formats,fixture=not a.live)
    urgent=sorted([r for r in rows if r.get("urgency_score",0)>=9],key=lambda p:-p["urgency_score"])
    market_cards=sorted([m for m in k+p if m.get("fair") is not None and
                   (m["taker_edge"] is None or m["taker_edge"]>=risk.floor or m.get("maker_limit") is not None or m["warning"])],
                   key=lambda m:(m["taker_edge"] is None,-(m["taker_edge"] or 0)))
    # Polymarket's side labels on named outcomes are shown instead of synthetic YES/NO.
    if a.live:
        strong=[m for m in market_cards if m["taker_edge"] is not None and m["taker_edge"]>=risk.floor and not m["warning"]]
        notes.append(f"Today: {len(strong)} after-fee take-price edges above the risk floor.")
        for m in strong[:8]:
            print("LIVE +EV:",newsletter_builder.market_text(m))
    recommendations=[];alerts=[]
    for m in market_cards:
        edge=m["taker_edge"]
        if edge is None or edge<risk.floor or m["warning"]:continue
        # Size is a hypothetical model budget, not executable order size.
        all_in=m["all_in"]
        if not 0<all_in<1:continue
        frac=max(0.,(m["fair"]-all_in)/(1-all_in))
        units=min(MAX_SLIP_UNITS,frac*KELLY_FRACTION*risk.bankroll/risk.unit_usd)*(.5 if risk.shield else 1.)
        risk_dollars=round_budget(units,unit_usd=risk.unit_usd)
        if risk_dollars:
            recommendations.append(dict(platform=m["platform"],sport="",urgency_score="",entry_structure="Exchange Taker",
                selection=m["title"]+" "+m["side"],entry_price_or_mult=round(all_in,6),fair_win_prob=m["fair"],edge_pct=edge*100,
                units=risk_dollars/risk.unit_usd,stake_usd=risk_dollars,meta={"type":"market","venue":m["platform"],
                "contract":m.get("condition_id") or m["id"],"side":m["side"],"all_in":all_in}))
        if edge>=.05:alerts.append((day+"|"+m["id"]+m["side"],newsletter_builder.market_text(m)))
    for s in slips:
        budget=s["stake_usd"]=round_budget(s["units"],unit_usd=risk.unit_usd)
        if not budget:continue
        fields=("id","game_id","player_id","player","sport","stat","line","side")
        picks=[{k:r[k] for k in fields if r.get(k) not in (None,"")} for r in s["picks"]]
        recommendations.append(dict(platform=s["platform"],sport=" / ".join(sorted({x["sport"] for x in picks})),
            urgency_score=max(r["urgency_score"] for r in s["picks"]),entry_structure=s["structure"],
            selection="; ".join(f"{x['player']} {x['side']} {x['line']} {x['stat']}" for x in picks),
            entry_price_or_mult=max(s["payout"].values()),fair_win_prob=round(s["fair"],6),edge_pct=round(s["edge"]*100,5),
            units=budget/risk.unit_usd,stake_usd=budget,meta={"type":"slip","picks":picks,"payout":s["payout"]}))
    alerts.extend((day+"|"+r["platform"]+"|"+r["id"],f"Research only: {r['platform']} {r['player']} {r['side']} {r['line']} {r['stat']} urgency {r['urgency_score']}/10.") for r in urgent)
    alerts.extend((day+"|"+"|".join(x["venues"]),newsletter_builder.arb_text(x)) for x in arb if x["verified"])
    added=log(ledger,recommendations,mode,now)
    sharp_props=[r for r in rows if r.get("sharp_fair") is not None]
    for r in sorted(sharp_props,key=lambda x:-x["sharp_fair"])[:12]:
        notes.append(f"DFS exact line: {r['platform']} {r['player']} {r['side']} {r['line']} {r['stat']}: {r['sharp_fair']:.1%} fair at {len(r['sharp_books'])} books; no single-leg DFS payout.")
    payload=newsletter_builder.write(base,day,mode,risk,market_cards,slips,arb,urgent,concentration(ledger,now.date()),notes)
    delivery=alert_bot.dispatch(base/"sent_alerts.json",alerts,enabled=a.live and a.send_alerts)
    if emit:print(payload)
    summary={"mode":mode,"markets":len(market_cards),"slips":len(slips),"cross_venue":len(arb),"urgent":len(urgent),
             "ledger_added":added,"alerts":delivery,"sportsbook_events":len(events) if a.live else 0,
             "positive_exchange_candidates":sum(m["taker_edge"] is not None and m["taker_edge"]>=risk.floor and not m["warning"] for m in market_cards),
             "dfs_sharp_matches":len(sharp_props),
             "top_exchange":[newsletter_builder.market_text(m) for m in market_cards if a.live and m["taker_edge"] is not None and m["taker_edge"]>=risk.floor and not m["warning"]][:8]}
    snapshot={"schema":1,"mode":mode,"updated_at":now.isoformat(timespec="seconds"),"bankroll":risk.bankroll,
              "minimum_edge":risk.min_edge,"effective_floor":risk.floor,"shield":risk.shield,
              "markets":[m for m in k+p if m.get("fair") is not None or m.get("warning")],
              "slips":slips,"cross":arb,"summary":summary,"notes":notes}
    temp=base/"DASHBOARD_SNAPSHOT.tmp"
    temp.write_text(json.dumps(snapshot,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    temp.replace(base/"DASHBOARD_SNAPSHOT.json")
    print(json.dumps(summary,sort_keys=True))
    return summary

def parser():
    p=argparse.ArgumentParser(description="Research only. Default: reproducible offline demonstration.")
    p.add_argument("--live",action="store_true");p.add_argument("--prizepicks",action="store_true")
    p.add_argument("--send-alerts",action="store_true");p.add_argument("--monitor",action="store_true")
    p.add_argument("--output",type=Path,default=Path("."));p.add_argument("--market-models",type=Path,default=Path("market_models.csv"))
    p.add_argument("--dfs-models",type=Path,default=Path("dfs_models.csv"));p.add_argument("--underdog",type=Path,default=Path("underdog_board.csv"))
    p.add_argument("--payouts",type=Path,default=Path("payouts.json"));p.add_argument("--quantity",type=int,default=600)
    p.add_argument("--seed",type=int,default=123)
    p.add_argument("--bankroll",type=float,default=BANKROLL)
    p.add_argument("--edge-floor",type=float,default=MIN_PREDICTION_EDGE)
    return p

def main():
    p=parser();a=p.parse_args()
    if (a.prizepicks or a.send_alerts) and not a.live:p.error("requires --live")
    if a.quantity<1:p.error("quantity must be positive")
    if not 1<=a.bankroll<=1_000_000 or not .015<=a.edge_floor<=.05:p.error("bankroll or base edge out of range")
    if not a.monitor:run(a);return
    if not a.live:p.error("monitor requires --live")
    while True:
        now=datetime.now(EASTERN)
        minutes=now.hour*60+now.minute
        if 960<=minutes<=1350:
            try:run(a,now)
            except (OSError,ValueError,RuntimeError) as exc:print("[WARN]",type(exc).__name__)
        time.sleep(600)

if __name__=="__main__":main()
