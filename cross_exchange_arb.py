from difflib import SequenceMatcher
import re

def norm(s): return " ".join(re.findall(r"[a-z0-9]+",str(s).lower()))

def candidates(kalshi, polymarket, max_cost=.985):
    out=[]
    for a in kalshi:
        for b in polymarket:
            if a.get("side") != "YES" or b.get("side") != "NO": continue
            if not (a.get("event_key") and a["event_key"]==b.get("event_key")):
                score=SequenceMatcher(None,norm(a["title"]),norm(b["title"])).ratio()
                if score < .88: continue
            a_cost,b_cost=a.get("all_in"),b.get("all_in")
            if a_cost is None or b_cost is None or a_cost+b_cost>=max_cost: continue
            quantity=min(a.get("quantity",0),b.get("quantity",0))
            if quantity<=0 or a.get("quantity")!=b.get("quantity"): continue
            verified=bool(a.get("event_key") and a["event_key"]==b.get("event_key") and
                          a.get("rules_key") and a["rules_key"]==b.get("rules_key") and
                          not a.get("warning") and not b.get("warning"))
            out.append({"title":a["title"],"cost":a_cost+b_cost,"quantity":quantity,
                        "label":"MATCHED SPREAD: legs not atomic" if verified else "REVIEW ONLY: equivalence unverified",
                        "verified":verified,"venues":[a["id"],b["id"]]})
    return sorted(out,key=lambda x:x["cost"])

def direct_comparison(pairs,quotes,max_cost=.985):
    result=[]
    for aid,bid,key in pairs:
        for a in quotes.get(aid,[]):
            for b in quotes.get(bid,[]):
                if a["side"]==b["side"] or a["quantity"]!=b["quantity"]:continue
                x,y=a.get("all_in"),b.get("all_in")
                if x is None or y is None or x+y>=max_cost:continue
                checked=bool(a.get("event_key") and a["event_key"]==b.get("event_key") and
                      a.get("rules_key") and a["rules_key"]==b.get("rules_key") and not a.get("warning") and not b.get("warning"))
                result.append({"title":a["title"]+" / "+b["title"],"cost":x+y,"quantity":a["quantity"],
                               "label":"MATCHED SPREAD: legs not atomic" if checked else "REVIEW ONLY: settlement rules unverified",
                               "verified":checked,"venues":[a["id"]+":"+a["side"],b["id"]+":"+b["side"]],
                               "match_key":key})
    return sorted(result,key=lambda x:x["cost"])
