import hashlib
import json
from pathlib import Path
import requests
from config import *

def dispatch(path, alerts, enabled=False, post=requests.post):
    path=Path(path)
    seen=set(json.loads(path.read_text()) if path.exists() else [])
    sinks={}
    if enabled and DISCORD_WEBHOOK_URL:
        if DISCORD_WEBHOOK_URL.startswith("https://discord.com/api/webhooks/"):
            sinks["discord"]=(DISCORD_WEBHOOK_URL,lambda msg:{"content":msg,"allowed_mentions":{"parse":[]}})
        else:print("[WARN] Invalid Discord webhook host")
    if enabled and TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        sinks["telegram"]=(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                           lambda msg:{"chat_id":TELEGRAM_CHAT_ID,"text":msg})
    pending=sent=0
    for key,message in alerts:
        if not sinks:
            pending+=1
            continue
        for name,(url,payload) in sinks.items():
            h=hashlib.sha256((name+"|"+key).encode()).hexdigest()
            if h in seen:continue
            pending+=1
            try:
                response=post(url,json=payload(message[:1900]),timeout=TIMEOUT,allow_redirects=False)
                if not 200<=response.status_code<300:raise ValueError("non-success response")
                if name=="telegram" and not response.json().get("ok",False):raise ValueError("message rejected")
            except (requests.RequestException,ValueError):
                print(f"[WARN] {name} delivery failed")
                continue
            seen.add(h);sent+=1
            tmp=path.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(seen)),encoding="utf-8");tmp.replace(path)
    return {"candidates":pending,"sent":sent}
