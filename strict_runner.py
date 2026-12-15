"""Live CLI/dashboard entry point: every logged play comes through verified research."""
from datetime import datetime
from pathlib import Path
import json
from config import EASTERN
from dfs_board_fetcher import load_csv
from ledger_and_grading import log
from research_engine import scan,stake_amount
from risk_manager import load

def run_verified(a,base,now,emit):
    from config import ODDS_API_KEY
    board=[]
    for path in (a.dfs_models,a.underdog):
        if path is not None:board.extend(load_csv(path))
    risk=load(base/"syndicate_ledger.csv",now.date().isoformat(),bankroll=a.bankroll,min_edge=a.edge_floor)
    budget=risk.bankroll*(.5 if risk.shield else 1.)
    result=scan(now,a.sport,a.parlay_size,budget,risk.floor,board,a.player_props)
    result["mode"]="research"
    result["bankroll"]=a.bankroll
    result["base_edge"]=a.edge_floor
    result["input_shape"]={"sport":a.sport,"parlay_size":a.parlay_size,"player_props":a.player_props}
    result["shield"]=risk.shield
    rows=[]
    for p in result["picks"]:
        stake=p["budget_usd"]; units=stake/risk.unit_usd
        if stake<=0:continue
        rows.append(dict(platform=p["sportsbook_price"]["book"],sport=p["sport"],urgency_score="",entry_structure="Verified research single",
                         selection=p["pick"],entry_price_or_mult=p["sportsbook_price"]["price"],fair_win_prob="",edge_pct="",
                         units=units,stake_usd=stake,meta={"type":"research","sport_key":p["sport_key"],
                         "espn_id":p["espn_id"],"espn_event":p["espn_event"],"start":p["start"],
                         "kind":p["kind"],"market":p["market"],"line":p["line"],"team_id":p["team_id"],
                         "player_id":p.get("player_id"),"player":p.get("player"),"direction":p.get("direction"),
                         "price":p["sportsbook_price"]["price"],"evidence_report":"RESEARCH_SNAPSHOT.json"}))
    added=log(base/"syndicate_ledger.csv",rows,"live",now)
    temp=base/"RESEARCH_SNAPSHOT.tmp"
    temp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2),encoding="utf-8");temp.replace(base/"RESEARCH_SNAPSHOT.json")
    text=f"# Today's verified sports card\n\n{now.isoformat(timespec='seconds')} · {a.sport}\n\n"
    text+=result["ticket"]["title"]+"\n"+result["ticket"]["why"]+"\n\n"
    for p in result["picks"]:
        text+=f"## {p['pick']} · {p['matchup']}\n"
        quote=p["price"].get("display_price") or f"{p['price']['price']:+d}"
        text+=f"{quote} at {p['price']['book']} · confidence {p['confidence']:.1f}/10 · suggested research budget ${p['budget_usd']:.2f}\n"
        text+="".join("- "+fact+"\n" for fact in p["facts"])
        text+="Sources:\n"+"".join(f"- {label}: {source}\n" for label,source in p["sources"].items())+"\n"
    text+="## Coverage\n"+"".join("- "+n+"\n" for n in result["notes"])
    text+="".join(f"- Skipped {n}: {reason}\n" for reason,n in result["rejected"])
    (base/"RESEARCH_CARD.md").write_text(text,encoding="utf-8")
    if emit:print(text)
    summary={"mode":"live","markets":0,"slips":0,"ledger_added":added,"picks":len(result["picks"]),
             "matchups_seen":result["events"],"top_pick":result["picks"][0]["pick"] if result["picks"] else None}
    print(json.dumps(summary,ensure_ascii=False,sort_keys=True));return summary
