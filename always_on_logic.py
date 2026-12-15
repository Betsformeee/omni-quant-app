"""Worker state, cautious learning, native ticket validation and pure calculator math."""
from collections import Counter,defaultdict
from copy import deepcopy
from datetime import datetime,timedelta
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
from hashlib import sha256
from itertools import combinations
from math import sqrt,isfinite
from pathlib import Path
from urllib.parse import urlsplit
import json
import re

from config import EASTERN
from live_odds import instant
from sports_sources import clean

VENUES=("Kalshi","Polymarket","Underdog")
SPORTS=("All","Tennis","NBA","NHL","NFL","MLB","Soccer","MMA")
ANGLES={"rest_edge":"Fresher lineup","opponent_defense":"Defense matchup","recent_form":"Recent form",
        "surface_edge":"Court surface","player_role":"Confirmed role change","steady_box_scores":"Steady player results",
        "short_rest":"Short rest","travel":"Road travel"}
MIN_GRADED=30
EMPTY_TICKET={"title":"Skip today","legs":[],"budget_usd":0.,"why":"No matchup cleared every check."}

def read_json(path,default=None):
    try:return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError,ValueError,TypeError):return {} if default is None else default

def write_json(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    temp.replace(path)

def fresh(stamp,now,mins):
    when=instant(stamp)
    return when is not None and -60<=(now-when).total_seconds()<=mins*60

def money(n):return Decimal(str(n)).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
def profit_multiplier(n):
    if isinstance(n,bool):raise ValueError("Enter valid odds.")
    d=Decimal(str(n))
    if not d.is_finite():raise ValueError("Enter valid odds.")
    if d>=100 and d==d.to_integral_value(): return 1+d/100
    if d<=-100 and d==d.to_integral_value():return 1+100/abs(d)
    if 1<d<100:return d
    raise ValueError("Use American odds like +120 or -140, or decimal odds like 1.90.")

def hedge(stake,a,b):
    try:
        s=money(stake);a,b=profit_multiplier(a),profit_multiplier(b)
        if not 0<s<=100000:raise ValueError("Enter a stake between $0.01 and $100,000.")
    except (InvalidOperation,TypeError):raise ValueError("Enter valid numbers.") from None
    target=s*a/b
    rounded=money(target)
    # Use the nearest cent with the larger worst-case payout, including a one-cent step either way.
    possibilities={rounded,rounded+Decimal(".01"),max(Decimal(0),rounded-Decimal(".01"))}
    outcomes=lambda h:(money(s*a-s-h),money(h*b-s-h))
    h=max(possibilities,key=lambda v:(min(outcomes(v)),-abs(v-target)))
    original,opposite=outcomes(h)
    return {"second_stake":str(h),"original_wins":str(original),"opposite_wins":str(opposite),
            "worst_case":str(min(original,opposite))}

def small_budget(bankroll,multiple=.0025):
    value=Decimal(str(bankroll))*Decimal(str(multiple))
    return float(value.quantize(Decimal(".01"),rounding="ROUND_DOWN"))

def _lower(w,n):
    p=w/n
    z=1.645; a=z*z
    return (p+a/(2*n)-z*sqrt((p*(1-p)+a/(4*n))/n))/(1+a/n)

def memory_from_ledger(rows,now):
    # One settled decision per game/group, recent data only. No pushes or demo rows.
    grouped=defaultdict(list);seen=set()
    window=(now.date()-timedelta(days=120)).isoformat()
    for r in sorted(rows,key=lambda q:(q.get("graded_date",""),q.get("timestamp",""),q.get("id",""))):
        if r.get("mode")!="live" or r.get("result") not in ("W","L") or not window<=r.get("graded_date","")<=now.date().isoformat():continue
        try:
            m=json.loads(r["meta"]); gain=float(r["profit_units"]); exposure=float(r["units"])
            if m.get("type") not in ("research","worker_research") or not isfinite(gain) or not isfinite(exposure) or exposure<=0:continue
            game=str(m.get("espn_id") or m.get("event_id"))
            if not game or game=="None":continue
        except (ValueError,KeyError,TypeError):continue
        groups=[("sport",str(r.get("sport",""))),("pick",str(m.get("kind","")))]
        groups.extend(("angle",a) for a in m.get("angles",[]) if a in ANGLES)
        for typ,name in groups:
            group=(typ,name)
            if not name or (game,group) in seen:continue
            seen.add((game,group));grouped[group].append((r["result"]=="W",gain,exposure))
    groups=[]
    for (typ,name),series in sorted(grouped.items()):
        n=len(series); w=sum(z[0] for z in series); profit=sum(z[1] for z in series); spent=sum(z[2] for z in series)
        split=max(1,round(n*.7));train=series[:split]; hold=series[split:]
        train_gain=sum(r[1] for r in train); hold_gain=sum(r[1] for r in hold)
        # Confidence moves only after enough results plus a consistent held-back chronological segment.
        # Wins alone cannot make a group hot; both samples must be net positive.
        good=n>=MIN_GRADED and len(hold)>=8 and train_gain>0 and hold_gain>0 and _lower(w,n)>.42 and profit/spent>=.03
        cold=n>=MIN_GRADED and len(hold)>=8 and train_gain<0 and hold_gain<0 and profit/spent<=-.07
        groups.append({"type":typ,"name":name,"label":ANGLES.get(name,{"winner":"Game winners","prop":"Player lines"}.get(name,name)),
                       "count":n,"wins":w,"net_units":round(profit,5),"return":round(profit/spent,5),
                       "held_back_count":len(hold),"status":"hot" if good else "cold" if cold else "learning",
                       "confidence_add":.25 if good else 0.,"extra_cushion":.01 if cold else 0.})
    return {"schema":1,"updated_at":now.isoformat(timespec="seconds"),"sample_floor":MIN_GRADED,"groups":groups,
            "qualified_samples":len({g for g,_ in seen})}

def adjust_verified(picks,memory,minimum=.015):
    entries={(g["type"],g["name"]):g for g in memory.get("groups",[])}
    out=[]
    for original in picks:
        p=deepcopy(original)
        if not p.get("verified_venue") or not p.get("facts") or {b.get("key") for b in p.get("books",[])}!={"pinnacle","draftkings","fanduel"}:continue
        tests=[entries.get(k,{}) for k in [("sport",p.get("sport")),("pick",p.get("kind")),*[("angle",a) for a in p.get("angles",[])]]]
        caution=max((float(x.get("extra_cushion",0.)) for x in tests),default=0.)
        price=p.get("price") or {}
        required=price.get("break_even")
        if required is None or float(p.get("support",0.))-required+1e-12<minimum+caution:continue
        gain=min(.3,max((float(x.get("confidence_add",0.)) for x in tests),default=0.))
        p["base_confidence"]=p["confidence"]
        p["confidence"]=min(9.8,round(p["confidence"]+gain,1))
        if gain:p["learning_note"]="Past results supported a small confidence bump. Today’s checks still had to pass."
        elif caution:p["learning_note"]="Past results made this pick clear a stricter price check."
        out.append(p)
    return sorted(out,key=lambda p:(-p["confidence"],-p["support"],str(p.get("id"))))

def board_key(event,player,line,side,market):
    return (str(event),clean(player),float(line),clean(side),str(market))
def und_price_key(row):
    return board_key(row["event_id"],row["player"],row["line"],row["side"],row["odds_market"])

def ticket_for_venue(picks,native,bankroll,venue="All",selection="All",requested="auto"):
    allowed=filtered(picks,venue,selection)
    if not allowed:return {**EMPTY_TICKET}
    venue_picks={p["id"]:p for p in allowed}
    valid=[]
    for combo in native:
        ids=combo.get("ids",[])
        if not isinstance(ids,list) or len(set(ids))!=len(ids) or not set(ids)<=set(venue_picks):continue
        legs=[venue_picks[i] for i in ids]
        if not 2<=len(legs)<=5 or len({r["event_id"] for r in legs})!=len(legs):continue
        if requested!="auto" and len(legs)!=int(requested):continue
        valid.append((combo,legs))
    if valid:
        # For the same legs, adding another condition never raises the probability of all winning.
        # Different tickets are ranked by a conservative signal, never presented as a calibrated chance.
        if requested=="auto":
            shortest=min(len(x[1]) for x in valid);valid=[x for x in valid if len(x[1])==shortest]
        combo,legs=max(valid,key=lambda pair:(min(x["support"] for x in pair[1]),sum(x["support"] for x in pair[1])))
        size=len(legs);flavor={2:"Higher-hit focus",3:"Balanced ticket",4:"Bigger payout",5:"Bigger payout"}[size]
        return {"title":f"{size}-Leg · {flavor}","legs":legs,"budget_usd":small_budget(bankroll),"where":combo["venue"],
                "quoted_payout":combo["gross"],"why":"Every leg passed and this exact set of legs has a current quoted payout. It can still lose."}
    straight=next((p for p in allowed if not p.get("slip_only")),None)
    if straight:
        return {"title":"1 Straight Pick","legs":[straight],"budget_usd":small_budget(bankroll,.005),
                "why":"No combined ticket could be verified. The app won’t combine plays across different apps or make up a payout."}
    return {**EMPTY_TICKET,"why":"The player lines passed some checks, but no exact ticket and payout could be verified."}

def filtered(picks,venue="All",sport="All"):
    return [p for p in picks if p.get("verified_venue") in VENUES and
      (venue=="All" or p["verified_venue"]==venue) and
      (sport=="All" or sport==p.get("sport") or (sport=="Tennis" and str(p.get("sport","")).startswith("Tennis")))]

def active_picks(data,now):
    when=instant(data.get("scan_at"))
    if not when or when.astimezone(EASTERN).date()!=now.astimezone(EASTERN).date() or not fresh(data.get("scan_at"),now,22) or data.get("status")!="ok":return []
    return [p for p in data.get("picks",[]) if fresh(p.get("quote_at"),now,15)
            and (t:=instant(p.get("start"))) and t>now]

def public_pick(p):
    allow=("id","event_id","espn_id","kind","sport","matchup","pick","start","confidence","budget_usd","support","facts",
           "sources","books","verified_venue","price","quote_at","slip_only","base_confidence","learning_note",
           "pace_preview","angles","line_moved","head_to_head")
    return {k:p[k] for k in allow if k in p}

def display_price(p):
    q=p.get("price",{})
    return q.get("display_price") or (f"{q['price']:+d}" if isinstance(q.get("price"),int) else "—")

def alert_key(p,kind):
    return sha256(f"{p.get('event_id')}|{p.get('instrument_id') or p.get('id')}|{p.get('verified_venue')}|{kind}".encode()).hexdigest()[:28]

def discord_valid(value):
    try:u=urlsplit(value)
    except ValueError:return False
    return (u.scheme=="https" and u.netloc=="discord.com" and not (u.query or u.fragment)
            and bool(re.fullmatch(r"/api/webhooks/[0-9]{5,30}/[A-Za-z0-9_-]{12,160}",u.path)))
