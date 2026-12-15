import itertools
import numpy as np
from scipy.special import ndtr
from scipy.stats import nbinom
from config import *

# These synthetic payout tables are for the offline demo, not current operator rules.
FIXTURE_FORMATS={"5-Flex":(5,{5:10.,4:2.,3:.4}),"6-Flex":(6,{6:25.,5:2.,4:.4}),
                 "3-Standard":(3,{3:6.}),"2-Promo-Power":(2,{2:3.})}

def simulate(rows, seed=123, n=SIMULATIONS):
    rng=np.random.default_rng(seed)
    games={g:rng.normal(size=n) for g in sorted({str(r.get("game") or r["id"]) for r in rows})}
    groups={g:rng.normal(size=n) for g in sorted({(str(r.get("game") or r["id"]),str(r.get("group") or r["id"])) for r in rows})}
    legs=[]
    for r in rows:
        try:line=float(r["line"])
        except (KeyError,TypeError,ValueError):continue
        try:mean,shape=(float(r[k]) for k in ("mean","shape"))
        except (KeyError,TypeError,ValueError):
            mean=shape=None
        if not np.isfinite(line):continue
        side=r.get("side","").upper()
        if side not in ("OVER","UNDER"):continue
        game=str(r.get("game") or r["id"]); group=(game,str(r.get("group") or r["id"]))
        normal=np.sqrt(.13)*games[game]+np.sqrt(.22)*groups[group]+np.sqrt(.65)*rng.normal(size=n)
        valid=mean is not None and np.isfinite([mean,shape]).all() and mean>0 and shape>0
        if valid:
            vals=nbinom.ppf(np.clip(ndtr(normal),1e-12,1-1e-12),shape,shape/(shape+mean))
            wins=vals>line if side=="OVER" else vals<line
            pushes=vals==line
        else:
            wins=None
            pushes=np.zeros(n,dtype=bool)
        sharp=r.get("sharp_fair")
        if sharp is not None and 0<float(sharp)<1 and line%1!=0:
            # Re-anchor marginal to consensus, preserving same-game copula rank.
            wins=ndtr(normal if side=="OVER" else -normal)>1-float(sharp)
        if wins is None:continue
        legs.append({**r,"p":float(wins.mean()),"push_probability":float(pushes.mean()),"wins":wins})
    return legs

def build(legs,risk, formats, fixture=False, pool_size=10, count=5):
    out=[]
    for venue in sorted({r["platform"] for r in legs}):
        eligible=[r for r in legs if r["platform"]==venue and r["push_probability"]==0 and
                  float(r["line"])%1 != 0 and r.get("kind") in ("standard","promo")]
        for label,spec in (formats if fixture else formats.get(venue,{})).items():
            if isinstance(spec,dict):
                n,payouts=spec["size"],spec["gross_by_hits"]
                promo_ids=set(spec.get("approved_promo_ids",[]))
            else:
                n,payouts=spec
                promo_ids=set()
            n=int(n);payout={int(k):float(v) for k,v in payouts.items()}
            if n not in (2,3,4,5,6) or not payout or any(not 0<=k<=n or not np.isfinite(v) or v<0 for k,v in payout.items()):continue
            normal=sorted((r for r in eligible if r["kind"]=="standard" and r["p"]>=.58),key=lambda r:r["p"],reverse=True)[:pool_size]
            promos=sorted((r for r in eligible if r["kind"]=="promo" and .75<=r["p"]<=.85),key=lambda r:r["p"],reverse=True)[:3]
            pool=normal+[r for r in promos if fixture or r["id"] in promo_ids]
            gross=np.array([payout.get(i,0.) for i in range(n+1)])
            found=[]
            for combo in itertools.combinations(pool,n):
                if len({r["player"] for r in combo})!=n:continue
                if n==2 and (fixture or ENFORCE_FLEX_PRIORITY) and not any(r["kind"]=="promo" for r in combo):continue
                if sum(r["kind"]=="promo" for r in combo)>1:continue
                hits=np.sum([r["wins"] for r in combo],axis=0)
                dist=np.bincount(hits,minlength=n+1)/len(hits)
                ev=float(dist@gross-1)
                if ev<=risk.floor:continue
                found.append((ev,combo,dist))
            for ev,combo,dist in sorted(found,key=lambda x:x[0],reverse=True)[:count]:
                # Compress repeated sample returns to a weighted set through the realized arrays.
                returns=gross[np.sum([r["wins"] for r in combo],axis=0)]-1
                out.append(dict(platform=venue,structure=label,edge=ev,fair=float(dist[-1]),units=risk.stake_units(returns),
                                picks=[{k:v for k,v in r.items() if k!="wins"} for r in combo],payout=payout,
                                hit_distribution=dist.tolist(),priority=(0 if ENFORCE_FLEX_PRIORITY and n in (5,6) else 1)))
    return sorted(out,key=lambda x:(x["priority"],-x["edge"]))
