"""Legacy filename. Stake standardization and platform concentration only."""
from datetime import date,timedelta
from config import UNIT_USD
from risk_manager import ledger_rows

def round_budget(units, increment=5, unit_usd=UNIT_USD):
    if increment<=0:raise ValueError("increment must be positive")
    return int(max(0,units)*unit_usd//increment)*increment

def concentration(path,day=None,limit=1000):
    day=day or date.today(); floor=(day-timedelta(days=6)).isoformat();ceil=day.isoformat()
    totals={}
    for r in ledger_rows(path):
        if r["platform"] in ("PrizePicks","Underdog") and floor<=r.get("graded_date","")<=ceil and r.get("profit_units") not in (None,""):
            totals[r["platform"]]=totals.get(r["platform"],0.)+float(r["profit_units"])*(float(r["stake_usd"])/float(r["units"]) if float(r["units"]) else UNIT_USD)
    return {k:v for k,v in totals.items() if v>limit}
