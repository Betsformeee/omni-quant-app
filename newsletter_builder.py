from html import escape
from pathlib import Path

def market_text(m):
    edge="unverified fee" if m["taker_edge"] is None else f"{m['taker_edge']:+.1%} modeled edge"
    limit="" if m.get("maker_limit") is None else f" | maker ceiling ${m['maker_limit']:.2f} (not an order)"
    return f"{m['platform']} {m['title']} {m.get('display_side',m['side'])} | fill ${m['price']:.3f} | {edge}{limit} {m.get('warning','')}"
def slip_text(s):
    picks="; ".join(f"{p['player']} {p['side']} {p['line']} {p['stat']}" for p in s["picks"])
    return f"{s['platform']} {s['structure']} | net EV {s['edge']:+.1%} | ${s['stake_usd']} model budget | {picks}"
def arb_text(a):
    return f"{a['label']}: {a['title']} | modeled cost ${a['cost']:.3f} across {a['quantity']} equal-sized shares"
def write(output,day,mode,risk,markets,slips,arb,urgent,concentration,notes):
    output=Path(output); reports=output/"reports";reports.mkdir(parents=True,exist_ok=True)
    status=f"{mode.upper()} • {'SHIELD ACTIVE' if risk.shield else 'NORMAL RISK'} • {risk.today_pnl:+.2f} units graded today"
    banner=("Synthetic demonstration only. No lines, athletes, payouts or results are real."
            if mode=="fixture" else "Read-only research. Prices and fees may change. Recommendations are not wagers and results are hypothetical.")
    blocks={"Exchange research":[market_text(m) for m in markets],"DFS model cards":[slip_text(s) for s in slips],
            "Cross-venue review":[arb_text(a) for a in arb],"Urgency Bump":[f"{p['platform']} {p['player']} {p['stat']} | urgency {p['urgency_score']}/10" for p in urgent],
            "Concentration / data notes":notes+[f"{name}: ${amount:,.0f} modeled net over seven days" for name,amount in concentration.items()]}
    name="VIP_SYNDICATE_CARD_"+day
    md="# "+name+"\n\n**"+status+"**\n\n"+banner+"\n"
    h='<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+escape(name)+'</title><style>body{background:#101522;color:#e8edf6;font:16px system-ui;margin:auto;padding:2rem;max-width:1100px}section{background:#1b2440;padding:1rem 1.4rem;margin:1rem 0;border-radius:14px;border:1px solid #435377}h1,h2{color:#8de6ce}li{padding:.45rem 0;overflow-wrap:anywhere}header p{color:#b4c9ec}</style><body><header><h1>'+escape(name)+'</h1><p>'+escape(status)+'</p><p>'+escape(banner)+'</p></header>'
    for title,lines in blocks.items():
        lines=lines or ["None."];
        md+="\n## "+title+"\n"+"\n".join("- "+l.replace("\n"," ") for l in lines)+"\n"
        h+="<section><h2>"+escape(title)+"</h2><ul>"+"".join("<li>"+escape(l)+"</li>" for l in lines)+"</ul></section>"
    (reports/(name+".md")).write_text(md,encoding="utf-8")
    (reports/(name+".html")).write_text(h+"</body></html>\n",encoding="utf-8")
    payload=("Use this research snapshot to check availability, injuries, payout terms, market timestamps and resolution rules. "
             "Use primary sources; don't present demo data as real or label spreads risk-free.\n\n"+md)
    (output/"CHATGPT_DAILY_PAYLOAD.txt").write_text(payload,encoding="utf-8")
    return payload
