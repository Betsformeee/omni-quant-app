from dataclasses import dataclass
from datetime import datetime
from config import *
import csv

def ledger_rows(path):
    if not path.exists(): return []
    with path.open(newline="",encoding="utf-8") as f: return list(csv.DictReader(f))

@dataclass
class Risk:
    today_pnl: float
    bankroll: float = BANKROLL
    min_edge: float = MIN_PREDICTION_EDGE
    @property
    def unit_usd(self):return self.bankroll/100
    @property
    def shield(self): return self.today_pnl <= DAILY_STOP_LOSS_UNITS
    @property
    def floor(self): return self.min_edge + (.01 if self.shield else 0.)
    def stake_units(self, outcome_net_returns):
        from scipy.optimize import minimize_scalar
        import numpy as np
        r = np.asarray(outcome_net_returns,dtype=float)
        if len(r)==0 or not np.isfinite(r).all() or r.min() < -1 or r.mean() <= 0: return 0.
        optimum = minimize_scalar(lambda f: -np.log1p(f*r).mean(), bounds=(0,.999), method="bounded")
        if not optimum.success: return 0.
        return min(MAX_SLIP_UNITS, optimum.x*KELLY_FRACTION*self.bankroll/self.unit_usd) * (.5 if self.shield else 1.)

def load(path, day=None, bankroll=BANKROLL, min_edge=MIN_PREDICTION_EDGE):
    day = day or datetime.now(EASTERN).date().isoformat()
    pnl = sum(float(r["profit_units"]) for r in ledger_rows(path)
              if r.get("graded_date")==day and r.get("profit_units") not in ("",None))
    return Risk(pnl,bankroll,min_edge)
