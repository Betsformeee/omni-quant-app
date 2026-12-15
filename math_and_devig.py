from decimal import Decimal, ROUND_CEILING
from math import isfinite
from scipy.optimize import brentq

def american_probability(odds):
    a = float(odds)
    if not isfinite(a) or abs(a) < 100:
        raise ValueError("expected American odds")
    return abs(a)/(abs(a)+100) if a < 0 else 100/(a+100)

def devig(probabilities, method="power"):
    p = tuple(map(float, probabilities))
    if len(p) < 2 or any(not 0 < x < 1 for x in p):
        raise ValueError("need two or more nondegenerate outcomes")
    if method == "multiplicative":
        return [x/sum(p) for x in p]
    if method != "power":
        raise ValueError("unknown devig method")
    hi = 1.
    while sum(x**hi for x in p) > 1:
        hi *= 2
    k = brentq(lambda k: sum(x**k for x in p)-1, 0., hi)
    return [x**k for x in p]

def break_even(multiplier, n):
    if multiplier <= 1 or not isinstance(n, int) or n < 1:
        raise ValueError("require multiplier > 1 and positive integer leg count")
    return multiplier**(-1/n)

def hit_distribution(probabilities):
    d = [1.]
    for p in probabilities:
        if not 0 <= p <= 1:
            raise ValueError("probability outside unit interval")
        nxt = [0.] * (len(d)+1)
        for i, w in enumerate(d):
            nxt[i] += w*(1-p)
            nxt[i+1] += w*p
        d = nxt
    return d

def flex_ev(probabilities, gross_payout_by_hits):
    return sum(p*gross_payout_by_hits.get(i, 0.) for i,p in enumerate(hit_distribution(probabilities)))-1

def kalshi_fee(contracts, price, rate=.07):
    if not 0 <= price <= 1 or contracts < 1 or int(contracts) != contracts or rate < 0:
        raise ValueError("invalid fee inputs")
    p, r = Decimal(str(price)), Decimal(str(rate))
    return float((Decimal(int(contracts))*r*p*(1-p)).quantize(Decimal(".01"), rounding=ROUND_CEILING))

def limit_quote(fair, ask, quantity, edge_floor, maker_rate=None, taker_rate=.07):
    taker_edge = fair-ask-kalshi_fee(quantity,ask,taker_rate)/quantity
    top = None if maker_rate is None else next((i/100 for i in range(99,0,-1)
        if i/100 < ask and fair-i/100-kalshi_fee(quantity,i/100,maker_rate)/quantity >= edge_floor), None)
    return {"taker_edge": taker_edge, "maker_limit": top,
            "flag": "MAKER_ONLY_LIMIT" if taker_edge < edge_floor and top is not None else ""}
