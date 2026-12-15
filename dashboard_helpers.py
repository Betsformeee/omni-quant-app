"""UI file validation, quote math and safe per-process scanner/settler invocation."""
from contextlib import nullcontext
import csv,hashlib,io,json,math,os,re,subprocess,sys,tempfile
from pathlib import Path
from datetime import datetime
from config import KELLY_FRACTION,MAX_SLIP_UNITS
from dfs_board_fetcher import INPUT_FIELDS,load_csv
from math_and_devig import kalshi_fee

ROOT=Path(__file__).resolve().parent
TABS=("Exchange", "DFS Slips", "ROI & Ledger")
PLATFORMS=("PrizePicks","Underdog")
MAX_ROWS=350
TARGET_EDGE=.035

def odds_key(secrets_get,env_get,configured):
    try:secret=secrets_get("ODDS_API_KEY")
    except (KeyError,FileNotFoundError):secret=""
    return next((s.strip() for s in [secret,env_get("ODDS_API_KEY"),configured] if isinstance(s,str) and s.strip()),"")

def read_snapshot(root,mode="live"):
    p=Path(root)/"DASHBOARD_SNAPSHOT.json"
    if not p.is_file():return {}
    try:
        content=json.loads(p.read_text(encoding="utf-8"))
        return content if content.get("schema")==1 and content.get("mode")==mode else {}
    except (OSError,ValueError,AttributeError):return {}

def maker_target(m,goal=TARGET_EDGE):
    fair=m.get("fair")
    ask=m.get("ask")
    if fair is None or ask is None:return None
    if m.get("platform")=="Kalshi":
        rate=m.get("maker_fee_rate")
        if rate is None:return None
        qty=int(m.get("quantity",0))
        if qty<1:return None
        calc=lambda price:kalshi_fee(qty,price,rate)/qty
    else:
        fee=m.get("maker_fee_per_share")
        if fee is None:return None
        calc=lambda price:fee
    for cents in range(99,0,-1):
        p=cents/100
        if p<ask-1e-10 and fair-p-calc(p)+1e-12>=goal:return cents
    return None

def quote_units(fair,all_in,shield=False):
    if fair is None or all_in is None or not 0<all_in<1 or fair<=all_in:return 0.
    return min(MAX_SLIP_UNITS,100*KELLY_FRACTION*(fair-all_in)/(1-all_in))*(.5 if shield else 1.)

def maker_units(m,cents,shield=False):
    if not cents:return 0.
    price=cents/100
    if m["platform"]=="Kalshi":fee=kalshi_fee(int(m["quantity"]),price,m["maker_fee_rate"])/int(m["quantity"])
    else:fee=m["maker_fee_per_share"]
    return quote_units(m["fair"],price+fee,shield)

def validate_rows(rows):
    valid=[]
    for i,source in enumerate(rows,2):
        if i>MAX_ROWS+1:raise ValueError(f"At most {MAX_ROWS} rows are supported.")
        if None in source:raise ValueError(f"Row {i}: unexpected extra columns.")
        x={k:str(source.get(k) or "").strip() for k in INPUT_FIELDS}
        if not any(x.values()):continue
        x["platform"]=next((p for p in PLATFORMS if p.casefold()==x["platform"].casefold()),"")
        x["sport"]=x["sport"].upper();x["side"]=x["side"].upper();x["kind"]=x["kind"].lower() or "standard"
        if not all(x[k] for k in ("platform","sport","player","stat","line","side")) or x["side"] not in ("OVER","UNDER"):
            raise ValueError(f"Row {i}: platform, sport, player, stat, line and OVER/UNDER side are required.")
        if x["kind"] not in ("standard","promo","demon","goblin"):raise ValueError(f"Row {i}: unsupported line kind.")
        if any(len(v)>180 or any(ord(c)<32 for c in v) for v in x.values()):raise ValueError(f"Row {i}: invalid or excessively long input.")
        for k in ("line","mean","shape","book_line","book_odds"):
            if not x[k]:continue
            try:num=float(x[k])
            except ValueError:raise ValueError(f"Row {i}: {k} must be numeric.") from None
            if not math.isfinite(num) or abs(num)>1_000_000 or (k in ("mean","shape") and num<=0):raise ValueError(f"Row {i}: invalid {k}.")
            x[k]=format(num,".12g")
        if bool(x["mean"])!=bool(x["shape"]):raise ValueError(f"Row {i}: mean and shape must be supplied together.")
        if x["commence_time"]:
            try:
                if datetime.fromisoformat(x["commence_time"].replace("Z","+00:00")).tzinfo is None:raise ValueError()
            except ValueError:raise ValueError(f"Row {i}: event time requires ISO 8601 and a timezone.") from None
        if not x["id"]:
            identity="|".join(x[k] for k in ("platform","sport","player","stat","line","side","event_id","commence_time"))
            x["id"]="upload-"+hashlib.sha256(identity.encode()).hexdigest()[:18]
        valid.append(x)
    if not valid:raise ValueError("No board rows found.")
    return valid

def parse_csv(raw):
    if len(raw)>2_000_000:raise ValueError("CSV must be under 2 MB.")
    try:
        reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig"),newline=""))
        need={"platform","sport","player","stat","line","side"}
        if not reader.fieldnames or not need.issubset(reader.fieldnames) or len(set(reader.fieldnames))!=len(reader.fieldnames):
            raise ValueError("CSV needs unique platform, sport, player, stat, line and side headers.")
        return validate_rows(reader)
    except (UnicodeError,csv.Error):raise ValueError("Could not read this UTF-8 CSV.") from None

def write_board(path,rows):
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,INPUT_FIELDS,extrasaction="ignore");w.writeheader();w.writerows(rows)

def parse_payouts(blob):
    if len(blob)>64_000:raise ValueError("Payout JSON must be under 64 KB.")
    try:data=json.loads(blob)
    except (ValueError,UnicodeError):raise ValueError("That is not valid payout JSON.") from None
    if not isinstance(data,dict) or set(data)-set(PLATFORMS):raise ValueError("Expected PrizePicks and/or Underdog at the top.")
    for group in data.values():
        if not isinstance(group,dict) or len(group)>15:raise ValueError("Invalid platform formats.")
        for name,spec in group.items():
            try:
                if len(name)>60:raise ValueError()
                if isinstance(spec,dict):
                    n,pay=spec["size"],spec["gross_by_hits"]
                    ids=spec.get("approved_promo_ids",[])
                    if not isinstance(ids,list) or len(ids)>100 or any(not isinstance(x,str) or len(x)>180 for x in ids):raise ValueError()
                else:n,pay=spec
                if type(n) is not int or not 2<=n<=6 or not isinstance(pay,dict) or not pay:raise ValueError()
                if any(not str(k).isdigit() or not 0<=int(k)<=n or type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=10000 for k,v in pay.items()):raise ValueError()
            except (KeyError,TypeError,ValueError):raise ValueError(f"Invalid payout schedule for {name}.") from None
    return data

def call_script(script,args,key=None,timeout=145):
    env=os.environ.copy()
    if key is not None:env["ODDS_API_KEY"]=key
    env["PYTHONDONTWRITEBYTECODE"]="1"
    try:return subprocess.run([sys.executable,str(ROOT/script),*map(str,args)],cwd=ROOT,env=env,
                  capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=timeout,check=False)
    except subprocess.TimeoutExpired:raise RuntimeError("Request timed out. Saved results were not replaced unless the scan completed.") from None
    except OSError:raise RuntimeError("Could not launch the local Python process.") from None

def run_dashboard_scan(root,bankroll,edge,key,rows=(),payout_override=None):
    root=Path(root)
    args=["--live","--prizepicks","--output",root,"--bankroll",bankroll,"--edge-floor",edge]
    context=tempfile.TemporaryDirectory(prefix="omni-input-") if rows or payout_override is not None else nullcontext(None)
    with context as d:
        if rows:
            temp=Path(d)
            for venue,flag,names in (("PrizePicks","--dfs-models","dfs_models.csv"),("Underdog","--underdog","underdog_board.csv")):
                local=load_csv(ROOT/names)
                merged={r["id"]:r for r in local if r.get("id")}
                merged.update({r["id"]:r for r in rows if r["platform"]==venue})
                path=temp/names;write_board(path,list(merged.values()));args.extend([flag,path])
        if payout_override is not None:
            file=Path(d)/"payouts.json";file.write_text(json.dumps(payout_override),encoding="utf-8");args.extend(["--payouts",file])
        result=call_script("run_syndicate.py",args,key)
    if result.returncode:raise RuntimeError("The scan stopped before it returned a usable result. Check the feeds, input files or an already-running scan.")
    snapshot=read_snapshot(root)
    if not snapshot:raise RuntimeError("The scanner did not save a live snapshot.")
    return snapshot

def grade_yesterday(root):
    result=call_script("auto_grader.py",["--live","--output",root],timeout=90)
    if result.returncode:raise RuntimeError("Could not grade yesterday. Existing ledger data was left available.")
    for offset,c in enumerate(result.stdout):
        if c=="{":
            try:
                data=json.loads(result.stdout[offset:])
                if "updated" in data:return data
            except ValueError:continue
    raise RuntimeError("The grader did not return a result.")


def read_research(root):
    p=Path(root)/"RESEARCH_SNAPSHOT.json"
    if not p.is_file():return {}
    try:
        obj=json.loads(p.read_text(encoding="utf-8"))
        return obj if obj.get("schema")==2 and obj.get("mode")=="research" else {}
    except (OSError,ValueError,AttributeError):return {}

def run_research_dashboard(root,bankroll,edge,key,sport,parlay_size,include_props,rows=()):
    root=Path(root)
    args=["--live","--output",root,"--bankroll",bankroll,"--edge-floor",edge,"--sport",sport,"--parlay-size",parlay_size]
    if not include_props:args.append("--no-player-props")
    context=tempfile.TemporaryDirectory(prefix="omni-research-board-") if rows else nullcontext(None)
    with context as d:
        if rows:
            for venue,flag,name in (("PrizePicks","--dfs-models","dfs_models.csv"),("Underdog","--underdog","underdog_board.csv")):
                merged={r["id"]:r for r in load_csv(ROOT/name) if r.get("id")}
                merged.update({r["id"]:r for r in rows if r["platform"]==venue})
                p=Path(d)/name;write_board(p,list(merged.values()));args.extend([flag,p])
        result=call_script("run_syndicate.py",args,key,timeout=340)
    if result.returncode:raise RuntimeError("The research scan did not finish. No new picks were shown.")
    saved=read_research(root)
    if not saved:raise RuntimeError("The scanner did not save a verified research card.")
    return saved
