from statistics import median
from config import *
from health_check import get_json
from math_and_devig import american_probability,devig
from cross_exchange_arb import norm

def score(row):
    try:
        signed_delta=(float(row["book_line"])-float(row["line"]))*(1 if row["side"].upper()=="OVER" else -1)
        odds=float(row["book_odds"])
        row["urgency_score"]=10 if signed_delta>=1.5 or (signed_delta>=0 and odds<=-145) else min(8,max(1,round(3+signed_delta*3+max(0,-odds-110)/30)))
    except (KeyError,ValueError,TypeError): row["urgency_score"]=1
    return row

def sharp_consensus(rows, request=get_json):
    if not ODDS_API_KEY: return rows
    cache={}
    for row in rows:
        key=tuple(row.get(k) for k in ("odds_sport","event_id","odds_market"))
        if not all(key): continue
        sport,event,market=key
        if not all(str(k).replace("_","").replace("-","").isalnum() for k in key): continue
        if key not in cache:
            data,_=request(f"{ODDS}/sports/{sport}/events/{event}/odds",apiKey=ODDS_API_KEY,regions="us,us2,eu",markets=market,oddsFormat="american")
            cache[key]=data.get("bookmakers",[])
        book_lines=[];fair=[];same_odds=[]
        side=row["side"].lower();other="under" if side=="over" else "over"
        for book in cache[key]:
            if book.get("key") not in SHARP_BOOKS:continue
            pairs={}
            for mk in book.get("markets",[]):
                for o in mk.get("outcomes",[]):
                    if norm(o.get("description",""))==norm(row["player"]) and o.get("point") is not None:
                        pairs.setdefault(float(o["point"]),{})[o["name"].lower()]=float(o["price"])
            complete={p:q for p,q in pairs.items() if side in q and other in q}
            if not complete:continue
            book_lines.append(min(complete,key=lambda p:abs(american_probability(complete[p][side])-.5)))
            p=float(row["line"])
            if p in complete:
                odds=complete[p]
                fair.append(devig([american_probability(odds[side]),american_probability(odds[other])])[0])
                same_odds.append(odds[side])
        if book_lines:row["book_line"]=median(book_lines)
        if same_odds:row["book_odds"]=median(same_odds);row["sharp_fair"]=median(fair)
    return rows
