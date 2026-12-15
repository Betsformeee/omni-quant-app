import json
from config import *
from health_check import get_json
from kalshi_scanner import walk
from resolution_risk_auditor import audit

def vwap_budget(asks, usd):
    quantity=0.;left=usd
    for price,size in sorted(asks):
        if not 0<price<1 or size<=0:continue
        spend=min(left,price*size);quantity+=spend/price;left-=spend
        if left<=1e-8:return usd/quantity
    return None

def evaluate(m, book, token, side, model, quantity=600):
    bids=[(float(x["price"]),float(x["size"])) for x in book.get("bids",[])]
    asks=[(float(x["price"]),float(x["size"])) for x in book.get("asks",[])]
    if not bids or not asks:return None
    bid=max(p for p,_ in bids);ask=min(p for p,_ in asks)
    liquidity=sum(p*n for p,n in asks)
    vwap=walk(asks,quantity)
    if vwap is None or liquidity<MIN_LIQUIDITY_USD or ask<bid-1e-8 or ask-bid>MAX_SPREAD+1e-8:return None
    p=float(model["fair_yes"]) if model.get("fair_yes") not in ("",None) else None
    fair=(p if side=="YES" else 1-p) if p is not None else None
    # A confirmed USDC per-share fee is supplied for the specific contract/size.
    fee=float(model["fee_usd_per_share"]) if model.get("fee_usd_per_share") not in ("",None) else None
    maker=float(model["maker_fee_usd_per_share"]) if model.get("maker_fee_usd_per_share") not in ("",None) else None
    if fee is None and m.get("feesEnabled") is False:
        fee=0.;maker=0. if maker is None else maker
    schedule=m.get("feeSchedule") or {}
    if fee is None and m.get("feesEnabled") is True and schedule.get("exponent")==1 and schedule.get("takerOnly") is True:
        rate=float(schedule["rate"])
        if 0<=rate<=1:
            # Per-price fee curve; round each level up as a conservative cost estimate.
            import math
            remaining=quantity;total=0.
            for price,size in sorted(asks):
                take=min(remaining,size)
                total+=math.ceil(1e5*take*rate*price*(1-price))/1e5
                remaining-=take
                if remaining<=1e-8:break
            fee=total/quantity
            maker=0. if maker is None else maker
    all_in=vwap+fee if fee is not None else None
    maker_limit=None if maker is None or fair is None else next((i/100 for i in range(99,0,-1) if i/100<ask and fair-i/100-maker>=float(model.get("floor",MIN_PREDICTION_EDGE))),None)
    return dict(id=token,title=m.get("question",""),platform="Polymarket",side=side,fair=fair,
                price=vwap,bid=bid,ask=ask,all_in=all_in,maker_limit=maker_limit,maker_fee_per_share=maker,
                taker_edge=None if all_in is None or fair is None else fair-all_in,quantity=quantity,liquidity=liquidity,
                budget_vwap={n:vwap_budget(asks,n) for n in (250,500,1000)},event_key=model.get("event_key"),
                condition_id=m.get("conditionId",""),rules_key=model.get("rules_key"),warning=audit(m.get("description")))

def sequence(x):
    return json.loads(x) if isinstance(x,str) else x or []

def live(models, quantity, floor, request=get_json):
    out=[]
    for condition,model in models.items():
        response,_=request(GAMMA+"/markets",active="true",closed="false",condition_ids=condition,limit=5)
        for m in response:
            if m.get("conditionId","").lower()!=condition.lower():continue
            for token,side in zip(sequence(m.get("clobTokenIds")),sequence(m.get("outcomes"))):
                side=side.upper()
                if side not in ("YES","NO"):continue
                book,_=request(CLOB+"/book",token_id=token)
                x=evaluate(m,book,token,side,{**model,"floor":floor},quantity)
                if x: out.append(x)
    return out

SPORT_TAGS={745:"basketball_nba",899:"icehockey_nhl",450:"americanfootball_nfl",306:"soccer_epl",101232:"tennis_atp",102123:"tennis_wta",100381:"baseball_mlb",100100:"soccer_usa_mls",279:"mma_mixed_martial_arts"}

def discover(now,request=get_json):
    from datetime import timedelta,timezone
    from concurrent.futures import ThreadPoolExecutor
    end=now.astimezone(EASTERN).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)
    def fmt(d):return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    def pack(m,tag=None,event=None):
        return {"platform":"Polymarket","id":m["conditionId"],"sports_key":SPORT_TAGS.get(tag),"market":m,
                "title":m.get("question",""),"endpoint":m.get("endDate"),"event":event or {}}
    def fetch(tag):
        try:
            if tag:
                data,_=request(GAMMA+"/events",tag_id=tag,active="true",closed="false",limit=100,
                    end_date_min=fmt(now),end_date_max=fmt(end))
                return [pack(m,tag,e) for e in data for m in e.get("markets",[]) if m.get("conditionId") and m.get("sportsMarketType")=="moneyline" and m.get("acceptingOrders",True)]
            data,_=request(GAMMA+"/markets",active="true",closed="false",limit=200,order="volume24hr",ascending="false")
            return [pack(m) for m in data if m.get("conditionId") and m.get("acceptingOrders",True)]
        except (OSError,ValueError,KeyError):return []
    with ThreadPoolExecutor(max_workers=5) as pool:
        pool_rows=list(pool.map(fetch,[None,*SPORT_TAGS]))
    return list({x["id"]:x for rows in pool_rows for x in rows}.values())
