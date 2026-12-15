from urllib.parse import quote
from config import *
from math_and_devig import kalshi_fee, limit_quote
from resolution_risk_auditor import audit
from health_check import get_json

def walk(levels, quantity):
    total=0.; left=quantity
    for price,size in sorted(levels):
        if not 0 < price < 1 or size <= 0: continue
        take=min(left,size)
        total+=price*take;left-=take
        if left <= 1e-8: return total/quantity
    return None

def evaluate(m, orderbook, model, quantity=600, floor=MIN_PREDICTION_EDGE):
    if model is None: return []
    b=orderbook.get("orderbook_fp") or orderbook.get("orderbook") or {}
    def side(k):
        dollars=b.get(k+"_dollars")
        return [(float(p),float(n)) for p,n in dollars] if dollars is not None else [(float(p)/100,float(n)) for p,n in (b.get(k) or [])]
    bids={k:side(k.lower()) for k in ("YES","NO")}
    fair_yes=float(model["fair_yes"]) if model.get("fair_yes") not in ("",None) else None
    warning=audit(m.get("rules_primary"),m.get("rules_secondary"))
    out=[]
    for k,own in bids.items():
        opp=bids["NO" if k=="YES" else "YES"]
        if not own or not opp: continue
        levels=[(round(1-p,4),n) for p,n in opp]
        ask=min(p for p,_ in levels);bid=max(p for p,_ in own)
        liquidity=sum(p*n for p,n in levels)
        vwap=walk(levels,quantity)
        if vwap is None or liquidity<MIN_LIQUIDITY_USD or ask<bid-1e-8 or ask-bid>MAX_SPREAD+1e-8: continue
        fair=(fair_yes if k=="YES" else 1-fair_yes) if fair_yes is not None else None
        taker=float(model["taker_rate"]) if model.get("taker_rate") not in (None,"") else None
        maker=float(model["maker_rate"]) if model.get("maker_rate") not in (None,"") else None
        q=limit_quote(fair,vwap,quantity,floor,maker,taker) if fair is not None and taker is not None else {"taker_edge":None,"maker_limit":None,"flag":""}
        if q["maker_limit"] is not None and q["maker_limit"]>=ask:
            q["maker_limit"]=round(ask-.01,2) if ask>.01 else None
        out.append(dict(q,id=m["ticker"],title=m["title"],platform="Kalshi",side=k,price=vwap,ask=ask,bid=bid,
            volume_24h=m.get("volume_24h_fp",m.get("volume_24h")),liquidity=liquidity,quantity=quantity,fair=fair,
            maker_fee_rate=maker,taker_fee_rate=taker,
            all_in=None if taker is None else vwap+kalshi_fee(quantity,vwap,taker)/quantity,
            event_key=model.get("event_key"),rules_key=model.get("rules_key"),warning=warning))
    return out

def live(models, quantity, floor, max_pages=2, request=get_json):
    found=[];cursor=""
    if not models: return found
    for _ in range(max_pages):
        params={"status":"open","limit":100}
        if cursor: params["cursor"]=cursor
        page,_=request(KALSHI+"/markets",**params)
        for m in page.get("markets",[]):
            key=m["ticker"]
            if key in models:
                book,_=request(KALSHI+"/markets/"+quote(key,safe="")+"/orderbook",depth=25)
                found.extend(evaluate(m,book,models[key],quantity,floor))
        cursor=page.get("cursor")
        if not cursor: break
    # Target explicit models not returned on early discovery pages.
    seen={x["id"] for x in found}
    for key in set(models)-seen:
        try:
            m,_=request(KALSHI+"/markets/"+quote(key,safe=""))
            market=m["market"]
            if market.get("status") not in ("active","open"): continue
            book,_=request(KALSHI+"/markets/"+quote(key,safe="")+"/orderbook",depth=25)
            found.extend(evaluate(market,book,models[key],quantity,floor))
        except (KeyError,ValueError,OSError) as exc:
            print("[WARN] Kalshi market skipped:",type(exc).__name__)
    return found

SERIES={"KXNBAGAME":"basketball_nba","KXNHLGAME":"icehockey_nhl","KXNFLGAME":"americanfootball_nfl","KXEPLGAME":"soccer_epl","KXMLSGAME":"soccer_usa_mls",
        "KXATPMATCH":"tennis_atp","KXWTAMATCH":"tennis_wta","KXMLBGAME":"baseball_mlb","KXUFCFIGHT":"mma_mixed_martial_arts"}

def discover(now,request=get_json):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta,timezone
    end=(now.astimezone(EASTERN).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=5))
    def fetch(series):
        try:
            q={"status":"open","limit":200,"min_close_ts":int(now.timestamp()),"mve_filter":"exclude"}
            if series:
                q.update(series_ticker=series,max_close_ts=int(end.timestamp()))
                s,_=request(KALSHI+"/series/"+series)
                profile=s.get("series",{})
            else:profile={}
            page,_=request(KALSHI+"/markets",**q)
            rows=[]
            for m in page.get("markets",[]):
                key=series or str(m.get("event_ticker","")).split("-")[0]
                expected=m.get("expected_expiration_time") or m.get("close_time")
                rows.append({"platform":"Kalshi","id":m["ticker"],"series":key,"sports_key":SERIES.get(key),
                             "market":m,"profile":profile,"title":m.get("title",""), "endpoint":expected})
            return rows
        except (OSError,ValueError,KeyError):return []
    with ThreadPoolExecutor(max_workers=5) as pool:
        found={x["id"]:x for rows in pool.map(fetch,[*SERIES,None]) for x in rows}
    return list(found.values())

def fee_profile(profile):
    kind=profile.get("fee_type")
    if kind not in ("quadratic","quadratic_with_maker_fees"):return {}
    try:mult=float(profile["fee_multiplier"])
    except (KeyError,TypeError,ValueError):return {}
    if not 0<=mult<=10:return {}
    return {"taker_rate":.07*mult,"maker_rate":.0175*mult if kind=="quadratic_with_maker_fees" else 0.}
