"""Read a private published card or run a local refresh; only named GitHub API files."""
from pathlib import Path
import csv,io,json,os,re
import requests
from always_on_logic import read_json
from dashboard_helpers import ROOT,write_board,call_script
from tempfile import TemporaryDirectory

MAX_BYTES=2_000_000

def fetch_github(repo,token,request=requests.get):
    if not token or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo or ""):return {}
    url=f"https://api.github.com/repos/{repo}/contents/latest_picks.json"
    try:
        res=request(url,params={"ref":"scanner-data"},headers={"Authorization":"Bearer "+token,
                    "Accept":"application/vnd.github.raw+json","X-GitHub-Api-Version":"2022-11-28"},timeout=4,allow_redirects=False)
        if res.status_code!=200 or len(res.content)>MAX_BYTES:return {}
        return valid(res.json())
    except (OSError,ValueError,TypeError):return {}

def valid(x):
    if not isinstance(x,dict) or x.get("schema")!=3 or not isinstance(x.get("picks"),list) or not isinstance(x.get("native_tickets"),list):return {}
    return x

def read_local(directory):
    return valid(read_json(Path(directory)/"latest_picks.json"))

def manual_scan(root,bankroll,sport,venue,key,extra=(),native=None):
    args=["--output",root,"--bankroll",bankroll,"--sport",sport,"--app",venue]
    with TemporaryDirectory(prefix="omni-mobile-in-") as td:
        p=Path(td)
        if extra:
            board=p/"underdog_board.csv";write_board(board,extra);args.extend(["--board",board])
        if native is not None:
            terms=p/"underdog_tickets.json";terms.write_text(json.dumps(native),encoding="utf-8");args.extend(["--tickets",terms])
        done=call_script("background_worker.py",args,key,timeout=480)
    if done.returncode:raise RuntimeError("Refresh didn’t finish. Showing the last saved card, if available.")
    saved=read_local(root)
    if not saved:raise RuntimeError("The scan did not publish a card.")
    return saved

def manual_grade(root):
    result=call_script("auto_grader.py",["--live","--output",root],timeout=90)
    if result.returncode:raise RuntimeError("The results check didn’t finish.")
    for i,c in enumerate(result.stdout):
        if c!="{":continue
        try:
            d=json.loads(result.stdout[i:])
            if "updated" in d:return d
        except ValueError:continue
    raise RuntimeError("No results summary came back.")

def parse_native(data):
    if len(data)>64_000:raise ValueError("Use a ticket file under 64 KB.")
    try:x=json.loads(data)
    except (ValueError,UnicodeError):raise ValueError("This isn’t a readable ticket file.") from None
    if not isinstance(x,list) or len(x)>120:raise ValueError("Enter a list of up to 120 authorized ticket quotes.")
    for r in x:
        if not isinstance(r,dict) or r.get("platform")!="Underdog" or r.get("format")!="all_win":
            raise ValueError("Ticket quote must be an Underdog all-win ticket.")
        ids=r.get("leg_ids")
        if not isinstance(ids,list) or not 2<=len(ids)<=5 or any(not isinstance(v,str) or len(v)>180 for v in ids):raise ValueError("Each ticket needs two to five exact board IDs.")
    return x
