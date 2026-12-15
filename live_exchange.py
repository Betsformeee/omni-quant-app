"""Bounded public discovery, market comparison and conservative moneyline matching."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import re
from urllib.parse import quote
from config import *
from health_check import get_json
from live_odds import candidate_event,instant,same,slug,summary,league_same
from cross_exchange_arb import norm
import kalshi_scanner as kal
import polymarket_scanner as poly

NON_MONEYLINE=re.compile(r"\b(total|spread|half|quarter|period|set|round|points|championship|finals|series|regulation only)\b",re.I)
KAL_DATE=re.compile(r"\boriginally scheduled for ([A-Za-z]+ \d{1,2}, \d{4})",re.I)

def kal_meta(x):
    m=x["market"];rules=str(m.get("rules_primary",""))
    mt=KAL_DATE.search(rules)
    day=None
    if mt:
        for fmt in ("%b %d, %Y","%B %d, %Y"):
            try:day=datetime.strptime(mt.group(1),fmt).date();break
            except ValueError:continue
    yes=m.get("yes_sub_title","")
    teams=re.search(r"\bwins the (.*?)\s+vs\.?\s+(.*?)\s+(?:Pro Basketball|Pro Hockey|Pro Football|Pro Baseball|Premier League|Tennis|MMA|UFC|game|match|fight)\b",rules,re.I)
    if x.get("sports_key") and teams and yes and day and not NON_MONEYLINE.search(x["title"]):
        names=[teams.group(1),teams.group(2)]
        if sum(same(yes,n) for n in names)==1:return names,yes,None,day
    return None

def poly_meta(x):
    m=x["market"];teams=poly.sequence(m.get("outcomes"))
    when=instant(m.get("gameStartTime")) or instant(x.get("event",{}).get("startTime"))
    event_title=x.get("event",{}).get("title","")
    names=re.split(r"\s+vs\.?\s+",event_title,flags=re.I)
    if x.get("sports_key") and m.get("sportsMarketType")=="moneyline" and len(teams)==2 and when:
        if len(names)==2 and set(v.lower() for v in teams)=={"yes","no"}:
            found=[n for n in names if re.search(r"\b"+re.escape(n)+r"\b",x["title"],re.I)]
            if len(found)==1 and re.search(r"\bwin\b",x["title"],re.I):return names,found[0],when,None
            return None
        if not set(v.lower() for v in teams)&{"yes","no","draw","tie"} and x["sports_key"] not in ("soccer_epl","soccer_usa_mls"):return teams,teams[0],when,None
    return None

def safe_moneyline(x,meta,event):
    if not (meta and event):return False
    mk=x["market"]
    if x["sports_key"] in ("tennis_atp","tennis_wta","mma_mixed_martial_arts"):
        return False  # Retirement, no-contest and draw are not consensus h2h defaults.
    ru=str(mk.get("rules_primary") or mk.get("description") or "").lower()
    if not ru or re.search(r"excluding overtime|regulation only|without overtime|excluding shootouts",ru):return False
    if x["sports_key"] in ("soccer_epl","soccer_usa_mls"):
        return bool(re.search(r"regular time|regulation|90 minutes",ru))
    return True

def review_match(a,b):
    ma,mb=a.get("auto_meta"),b.get("auto_meta")
    if ma and mb and a.get("sports_key")==b.get("sports_key"):
        an,ay,_,ad=ma;bn,by,bt,_=mb
        if not ad or not bt or ad!=bt.astimezone(EASTERN).date():return None
        eq=lambda x,y:league_same(x,y,a["sports_key"])
        if not ((eq(an[0],bn[0]) and eq(an[1],bn[1])) or (eq(an[0],bn[1]) and eq(an[1],bn[0]))):
            return None
        if not eq(ay,by):return None
        return "sports:"+a["series"]+":"+ad.isoformat()+":"+slug(ay)+":"+":".join(sorted(map(slug,an)))
    at,bt=instant(a.get("endpoint")),instant(b.get("endpoint"))
    title=norm(a["title"])
    # Exact proposition after removing 'Will'; dates still require human review.
    other=norm(b["title"])
    title=title.removeprefix("will ");other=other.removeprefix("will ")
    if len(title)<26 or title!=other or not at or not bt or abs((at-bt).total_seconds())>36*3600:return None
    return "title:"+title

def target_quotes(x,model,quantity,floor,request=get_json):
    m=x["market"];source=x["platform"];key=x["id"];out=[]
    if source=="Kalshi":
        profile=x.get("profile",{})
        if not profile and x.get("series"):
            try:profile=request(KALSHI+"/series/"+quote(x["series"],safe=""))[0]["series"]
            except (OSError,KeyError,ValueError):profile={}
        model={**kal.fee_profile(profile),**model}
        data,_=request(KALSHI+"/markets/"+quote(key,safe="")+"/orderbook",depth=25)
        out=kal.evaluate(m,data,model,quantity,floor)
        if "auto" in model:
            for line in out:
                # An overtime inclusion keyword is expected for normal game winners.
                ru=" ".join(str(m.get(k,"")) for k in ("rules_primary","rules_secondary"))
                if re.search(r"including overtime|includ\w+ any overtime|including any overtime",ru,re.I):
                    if line.get("warning","").endswith("verify overtime"):line["warning"]=""
    else:
        outcomes=poly.sequence(m.get("outcomes"));tokens=poly.sequence(m.get("clobTokenIds"))
        if len(outcomes)!=2 or len(tokens)!=2:return []
        for i,(token,name) in enumerate(zip(tokens,outcomes)):
            book,_=request(CLOB+"/book",token_id=token)
            side=name.upper() if name.upper() in ("YES","NO") else ("YES" if i==0 else "NO")
            q=poly.evaluate(m,book,token,side,{**model,"floor":floor},quantity)
            if q:
                q["display_side"]=name
                if "auto" in model and q.get("warning","").endswith("verify overtime") and re.search(r"includ\w+ (?:any |all )?overtime",str(m.get("description","")),re.I):
                    q["warning"]=""
                out.append(q)
    for q in out:
        q["discovery_id"]=key
        if model.get("auto"):
            q["books"]=model["auto"]
            q["model_source"]="two-or-more book de-vig consensus"
            q["model_event_id"]=model.get("model_event_id")
            q["model_outcome"]=model.get("model_yes_name") if q["side"]=="YES" else model.get("model_no_name")
    return out

def scan(now,events,manual,quantity,floor,request=get_json):
    with ThreadPoolExecutor(max_workers=2) as pool:
        kf=pool.submit(kal.discover,now,request);pf=pool.submit(poly.discover,now,request)
        kk,pp=kf.result(),pf.result()
    for x in kk+pp:x["auto_meta"]=(kal_meta(x) if x["platform"]=="Kalshi" else poly_meta(x))
    pairs=[]
    for a in kk:
        for b in pp:
            key=review_match(a,b)
            if key:pairs.append((a["id"],b["id"],key))
    # Distinct candidates, prioritize the sportsbook models then bounded cross-only checks.
    pair_ids={k for a,b,_ in pairs for k in (a,b)}
    selected=[]
    for x in kk+pp:
        meta=x["auto_meta"];platform=x["platform"].lower()
        supplied=manual[platform].get(x["id"])
        auto=None
        if meta:
            teams,yes,t,day=meta
            event=candidate_event(events,teams,t,x["sports_key"],day)
            if safe_moneyline(x,meta,event):
                s=summary(event)
                if s:
                    match=[name for name in s["fair"] if name!="Draw" and league_same(name,yes,x["sports_key"])]
                    if len(match)==1:
                        no_names=[n for n in s["fair"] if n!=match[0]]
                        auto={"fair_yes":s["fair"][match[0]],"auto":s["books"],"model_event_id":event["id"],
                              "model_yes_name":match[0],"model_no_name":no_names[0] if len(no_names)==1 else None}
        if supplied or auto or x["id"] in pair_ids:
            selected.append((x,supplied or auto or {},(0 if (supplied or auto) else 1)))
    selected=sorted(selected,key=lambda task:task[2])[:100]
    errors=Counter()
    def get(task):
        x,model,_=task
        try:return x["id"],target_quotes(x,model,quantity,floor,request),None
        except (OSError,ValueError,KeyError,TypeError) as exc:return x["id"],[],type(exc).__name__
    by_id={}
    with ThreadPoolExecutor(max_workers=7) as pool:
        for key,rows,err in pool.map(get,selected):
            by_id[key]=rows
            if err:errors[err]+=1
    k=[q for x in kk for q in by_id.get(x["id"],[])]
    p=[q for x in pp for q in by_id.get(x["id"],[])]
    from cross_exchange_arb import direct_comparison
    cross=direct_comparison(pairs,by_id)
    notes=[f"Public discovery: {len(kk)} Kalshi and {len(pp)} Polymarket listings; {len(pairs)} direct title/event match(es).",
           f"Priced matched books at actual depth: {sum(q.get('fair') is not None for q in k+p)} sides; {len(cross)} direct comparisons below cost threshold."]
    if errors:notes.append("Depth requests skipped: "+", ".join(f"{kind} × {n}" for kind,n in sorted(errors.items())))
    return k,p,cross,notes
