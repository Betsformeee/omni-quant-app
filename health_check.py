import requests
from config import *

def get_json(url, **params):
    r = requests.get(url, params=params, timeout=TIMEOUT, headers={"Accept":"application/json","User-Agent":"OmniResearch/1.0"})
    r.raise_for_status()
    return r.json(), r.headers

def run(live=False, include_prizepicks=False):
    if not live:
        print("[GREEN] Offline fixture mode. No network or notifications.")
        return {"mode":"fixture"}
    checks = [("Kalshi",KALSHI+"/markets",{"status":"open","limit":1}),
              ("Polymarket",GAMMA+"/markets",{"active":"true","closed":"false","limit":1})]
    if include_prizepicks:
        checks.append(("PrizePicks",PRIZEPICKS,{"per_page":1}))
    if ODDS_API_KEY:
        checks.append(("Odds API",ODDS+"/sports",{"apiKey":ODDS_API_KEY}))
    status = {}
    for name,url,params in checks:
        try:
            _,h = get_json(url,**params)
            status[name] = "OK" if name != "Odds API" else "quota remaining: "+h.get("x-requests-remaining","not reported")
            print(f"[GREEN] {name}: {status[name]}")
        except (requests.RequestException,ValueError) as exc:
            status[name] = "unavailable ("+type(exc).__name__+")"
            print(f"[RED] {name}: {status[name]}")
    if not ODDS_API_KEY: print("[SKIP] Odds API: no key")
    if not include_prizepicks: print("[SKIP] PrizePicks: opt-in only")
    return status

if __name__ == "__main__":
    import argparse
    p=argparse.ArgumentParser();p.add_argument("--live",action="store_true");p.add_argument("--prizepicks",action="store_true")
    a=p.parse_args();run(a.live,a.prizepicks)
