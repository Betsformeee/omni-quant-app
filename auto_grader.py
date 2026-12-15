import argparse,csv,json
from collections import defaultdict
from datetime import datetime,timedelta,date
from pathlib import Path
from urllib.parse import quote
from config import *
from health_check import get_json
from ledger_and_grading import save
from risk_manager import ledger_rows

def get_contract(meta):
    if meta["venue"]=="Kalshi":
        obj,_=get_json(KALSHI+"/markets/"+quote(meta["contract"],safe=""))
        m=obj["market"]
        if m.get("status") not in ("finalized","settled"):return None
        side=m.get("result","").upper()
        return side if side in ("YES","NO","VOID") else None
    obj,_=get_json(GAMMA+"/markets",condition_ids=meta["contract"],closed="true")
    from polymarket_scanner import sequence
    for m in obj:
        if m.get("conditionId","").lower()!=meta["contract"].lower():continue
        if m.get("umaResolutionStatus")!="resolved":continue
        winners=[str(k).upper() for k,p in zip(sequence(m["outcomes"]),sequence(m["outcomePrices"])) if float(p)==1.]
        if len(winners)==1 and winners[0] in ("YES","NO"):return winners[0]
    return None

def nba_value(pick,cache):
    gid=pick.get("game_id");pid=pick.get("player_id")
    if not gid or not pid or pick.get("sport","").upper()!="NBA":return None
    if gid not in cache:
        from nba_api.stats.endpoints import boxscoresummaryv2,boxscoretraditionalv3
        summary=boxscoresummaryv2.BoxScoreSummaryV2(game_id=gid,timeout=TIMEOUT).game_summary.get_data_frame()
        if summary.empty or int(summary.iloc[0]["GAME_STATUS_ID"])!=3:return None
        cache[gid]=boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=gid,timeout=TIMEOUT).player_stats.get_data_frame()
    df=cache[gid]
    matching=df[df["personId"].astype(str)==str(pid)]
    if len(matching)!=1:return None
    row=matching.iloc[0];minutes=str(row.get("minutes","")).strip()
    if not minutes or minutes in ("None","0","0.0","0:00","00:00","nan"):return None
    cols={"points":"points","rebounds":"reboundsTotal","assists":"assists","steals":"steals","blocks":"blocks","3-pt made":"threePointersMade"}
    key=cols.get(pick["stat"].lower())
    if not key:return None
    value=float(row[key])
    return value if value==value else None

def grade(path,day,settlements=None,live=False,graded_day=None):
    data=ledger_rows(path);cache={};updated=0;manual=settlements or {}
    today=graded_day or datetime.now(EASTERN).date().isoformat()
    for row in data:
        if row["date"]!=day or row["result"]:continue
        meta=json.loads(row["meta"]); outcome=None
        if row["id"] in manual:
            record=manual[row["id"]];outcome=(record["result"],float(record["profit_units"]))
            import math
            if outcome[0] not in ("W","L","P") or not math.isfinite(outcome[1]) or (outcome[0]!="W" and outcome[1]>0) or (outcome[0]=="W" and outcome[1]<0):
                raise ValueError("invalid reviewed settlement")
        elif live and row["mode"]=="live":
            try:
                units=float(row["units"])
                if meta.get("type")=="market":
                    resolved=get_contract(meta)
                    if resolved=="VOID":outcome=("P",0.)
                    elif resolved in ("YES","NO"):
                        won=resolved==meta["side"]
                        outcome=("W",units*(1/float(meta["all_in"])-1)) if won else ("L",-units)
                elif meta.get("type")=="worker_research":
                    if meta["venue"]=="Kalshi":
                        resolved=get_contract(meta)
                        decision=None if resolved is None else "P" if resolved=="VOID" else "W" if resolved==meta["side"] else "L"
                    else:
                        from polymarket_scanner import sequence
                        data,_=get_json(GAMMA+"/markets",condition_ids=meta["contract"],closed="true")
                        decision=None
                        for m in data:
                            if m.get("conditionId","").lower()!=meta["contract"].lower() or m.get("umaResolutionStatus")!="resolved":continue
                            values=[float(p) for p in sequence(m.get("outcomePrices"))]
                            tokens=sequence(m.get("clobTokenIds"))
                            if len(tokens)==len(values)==2 and values.count(1.)==1 and values.count(0.)==1 and meta.get("token") in tokens:
                                decision="W" if tokens[values.index(1.)]==meta["token"] else "L"
                    if decision:
                        net=units*(1/float(meta["all_in"])-1) if decision=="W" else -units if decision=="L" else 0.
                        outcome=(decision,net)
                elif meta.get("type")=="research":
                    from research_grading import result as research_result
                    settled=research_result(meta,cache)
                    if settled is not None:
                        odds=int(meta["price"])
                        win_factor=odds/100 if odds>0 else 100/abs(odds)
                        outcome=("W",units*win_factor) if settled else ("L",-units)
                elif meta.get("type")=="slip":
                    values=[nba_value(p,cache) for p in meta["picks"]]
                    if None not in values and all(v!=float(p["line"]) for v,p in zip(values,meta["picks"])):
                        hits=sum((v>float(p["line"]))==(p["side"]=="OVER") for v,p in zip(values,meta["picks"]))
                        gross=meta["payout"].get(str(hits),0.)
                        profit=units*(gross-1)
                        outcome=(("W" if profit>0 else "L" if profit<0 else "P"),profit)
            except (KeyError,ValueError,IndexError,OSError,TypeError) as exc:
                print("[WARN] Grade left pending:",type(exc).__name__)
        if outcome:
            row["result"],row["profit_units"]=outcome
            row["graded_date"]=today;updated+=1
    if updated:save(path,data)
    return updated

def audit(rows,mode):
    counts=defaultdict(lambda:[0,0,0.,0.])
    done=[r for r in rows if r["mode"]==mode and r["result"]]
    for r in done:
        for key in ("ALL",r["platform"]):
            s=counts[key];s[0]+=r["result"]!="P";s[1]+=r["result"]=="W";s[2]+=float(r["profit_units"]);s[3]+=float(r["units"])
    if not done:return {"settled":0}
    metrics={k:{"win_pct":100*w/n if n else None,"net_units":p,"roi_pct":100*p/u if u else None} for k,(n,w,p,u) in counts.items()}
    venues=[k for k in metrics if k!="ALL" and metrics[k]["roi_pct"] is not None]
    return {"settled":len(done),"best_platform":max(venues,key=lambda k:metrics[k]["roi_pct"]) if venues else None,"results":metrics}

def main():
    p=argparse.ArgumentParser();p.add_argument("--date",type=date.fromisoformat);p.add_argument("--output",type=Path,default=Path("."))
    p.add_argument("--live",action="store_true");p.add_argument("--settlements",type=Path);a=p.parse_args()
    day=(a.date or datetime.now(EASTERN).date()-timedelta(days=1)).isoformat();mode="live" if a.live else "fixture"
    path=(a.output if a.live else a.output/"demo")/"syndicate_ledger.csv"
    manual={}
    if a.settlements:
        with a.settlements.open(newline="",encoding="utf-8") as f:manual={x["id"]:x for x in csv.DictReader(f)}
    n=grade(path,day,manual,a.live)
    print(json.dumps({"day":day,"updated":n,"mode":mode,"performance_audit":audit(ledger_rows(path),mode)},indent=2))
if __name__=="__main__":main()
