import csv, hashlib, json
from datetime import datetime
from config import EASTERN
from risk_manager import ledger_rows
FIELDS="date timestamp platform sport urgency_score entry_structure selection entry_price_or_mult fair_win_prob edge_pct units stake_usd result profit_units id meta graded_date mode".split()

def save(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,FIELDS,extrasaction="ignore");w.writeheader();w.writerows(rows)
    tmp.replace(path)

def log(path, items, mode, now=None):
    now=now or datetime.now(EASTERN)
    old=ledger_rows(path);seen={x["id"] for x in old};n=0
    for m in items:
        s=m["selection"]
        identity=[mode,now.date().isoformat(),m["platform"],m["entry_structure"],s,m.get("entry_price_or_mult"),m["meta"]]
        key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:20]
        if key in seen:continue
        old.append({**m,"id":key,"date":now.date().isoformat(),"timestamp":now.isoformat(timespec="seconds"),
                    "meta":json.dumps(m["meta"],sort_keys=True),"mode":mode,"result":"","profit_units":"","graded_date":""})
        seen.add(key);n+=1
    if n or not path.exists():save(path,old)
    return n
