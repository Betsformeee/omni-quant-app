"""Public ESPN sources and normalizers. Missing or ambiguous values stay missing."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta,datetime,timezone
from statistics import mean
from urllib.parse import urlencode
import re,unicodedata
from health_check import get_json
from live_odds import instant,league_same
from config import EASTERN

ESPN_BASE="https://site.api.espn.com/apis/site/v2/sports/"
ROUTES={
 "basketball_nba":("NBA","basketball/nba","nba",12,16),
 "icehockey_nhl":("NHL","hockey/nhl","nhl",2,16),
 "americanfootball_nfl":("NFL","football/nfl","nfl",8,16),
 "baseball_mlb":("MLB","baseball/mlb","mlb",3,16),
 "soccer_epl":("Soccer","soccer/eng.1","soccer",2,10),
 "soccer_usa_mls":("Soccer","soccer/usa.1","soccer",2,12),
 "mma_mixed_martial_arts":("MMA","mma/ufc","mma",None,None)
}
SPORTS=("All Sports","Tennis (ATP & WTA)","NBA","NHL","NFL","MLB","Soccer","MMA")

def clean(s):
    stripped="".join(c for c in unicodedata.normalize("NFKD",str(s or "")).casefold() if not unicodedata.combining(c))
    words=re.findall(r"[a-z0-9]+",stripped)
    return " ".join(w for w in words if w not in ("jr","sr","ii","iii","iv"))

def route(sport_key):
    if str(sport_key).startswith("tennis_atp"):return ("Tennis (ATP & WTA)","tennis/atp","tennis",None,None)
    if str(sport_key).startswith("tennis_wta"):return ("Tennis (ATP & WTA)","tennis/wta","tennis",None,None)
    return ROUTES.get(sport_key)

def url(path,endpoint,**params):
    return ESPN_BASE+path+"/"+endpoint+("?"+urlencode(params) if params else "")

def score(v):
    if isinstance(v,dict):v=v.get("value",v.get("displayValue"))
    try:return float(v)
    except (TypeError,ValueError):return None

OFFICIAL_SURFACES={
 "australian open":("Hard","https://ausopen.com/"),
 "french open":("Clay","https://www.rolandgarros.com/en-us/"),
 "roland garros":("Clay","https://www.rolandgarros.com/en-us/"),
 "wimbledon":("Grass","https://www.wimbledon.com/"),
 "us open":("Hard","https://www.usopen.org/"),
 "erste bank open":("Hard","https://www.atptour.com/en/tournaments/vienna-2/337/overview"),
 "guadalajara open":("Hard","https://www.wtatennis.com/tournaments/2075/guadalajara/2026/"),
 "cincinnati open":("Hard","https://www.wtatennis.com/tournaments/cincinnati-open"),
 "guangzhou open":("Hard","https://www.wtatennis.com/tournaments/1023/guangzhou/2026/"),
 "prudential hong kong tennis open":("Hard","https://www.wtatennis.com/tournaments/1074/prudential-hong-kong-tennis-open/2026"),
 "hong kong open":("Hard","https://www.wtatennis.com/tournaments/1074/prudential-hong-kong-tennis-open/2026"),
 "wuhan open":("Hard","https://www.wtatennis.com/tournaments/wuhan-open"),
 "jiangxi open":("Hard","https://www.wtatennis.com/tournaments/1165/jiangxi-open/2026/"),
}
def surf(event,comp):
    # Require explicit court surface data. Do not infer it from a city or tournament name.
    for item in (comp,event,comp.get("venue",{}),event.get("venue",{})):
        if not isinstance(item,dict):continue
        for key in ("surface","courtSurface","surfaceType"):
            v=item.get(key)
            if isinstance(v,dict):v=v.get("name") or v.get("displayName") or v.get("type")
            if v:
                c=clean(v)
                if c in ("hard","hard court","indoor hard","outdoor hard","hardcourt"):return "Hard"
                if c in ("clay","clay court","red clay","green clay"):return "Clay"
                if c in ("grass","grass court"):return "Grass"
    known=OFFICIAL_SURFACES.get(clean(event.get("name","")))
    return known[0] if known else None

def competitions(data,individual=""):
    for e in data.get("events",[]):
        if individual=="tennis":
            for g in e.get("groupings",[]):
                group=g.get("grouping",{})
                if group.get("slug") not in ("mens-singles","womens-singles"):continue
                for c in g.get("competitions",[]):yield e,c
        else:
            for c in e.get("competitions",[]):yield e,c

def normalized(data,individual=""):
    for event,comp in competitions(data,individual):
        dt=instant(comp.get("date") or comp.get("startDate") or event.get("date"))
        cid=str(comp.get("id") or event.get("id") or "")
        status=(comp.get("status") or event.get("status") or {}).get("type") or {}
        if not cid or not dt or not status:continue
        detail=clean(" ".join(str(status.get(k,"")) for k in ("name","description","detail","shortDetail")))
        bad=bool(re.search(r"\b(cancelled|canceled|postponed|walkover|retired|retirement|withdrawn|withdrawal|no contest|abandoned|forfeit|ret|wo)\b",detail))
        rows=[]
        for c in comp.get("competitors",[]):
            ent=(c.get("athlete") if individual else c.get("team")) or {}
            name=ent.get("displayName") or ent.get("fullName")
            cid2=str(ent.get("id") or c.get("id") or "")
            if not name or not cid2:continue
            rows.append({"id":cid2,"name":name,"score":score(c.get("score")),"winner":c.get("winner"),
                        "set_scores":[score(x.get("value")) for x in c.get("linescores",[]) if isinstance(x,dict)] if individual=="tennis" else [],
                        "home":c.get("homeAway"),"aliases":[v for v in (ent.get("shortDisplayName"),ent.get("location"),ent.get("name"),ent.get("abbreviation")) if v]})
        if len(rows)!=2:continue
        place=comp.get("venue") or event.get("venue") or {}
        address=place.get("address") or {}
        city=", ".join(str(address[k]) for k in ("city","state","country") if address.get(k))
        if not city and place.get("displayName"):city=str(place["displayName"])
        valid_sets=0
        if individual=="tennis":
            for x,y in zip(rows[0]["set_scores"],rows[1]["set_scores"]):
                if x is not None and y is not None and (max(x,y)>=10 and abs(x-y)>=2 or max(x,y)==7 and min(x,y) in (5,6) or max(x,y)==6 and abs(x-y)>=2):valid_sets+=1
        yield {"id":cid,"event_id":str(event.get("id") or cid),"date":dt,"state":status.get("state"),"complete":status.get("completed") is True,
               "city":city,"sets":valid_sets if valid_sets else None,
               "bad":bad,"detail":detail,"teams":rows,"surface":surf(event,comp),"tournament":event.get("name",""),
               "neutral":comp.get("neutralSite") is True}

def past(rows,now,individual=False):
    history=defaultdict(list)
    seen=set()
    for game in sorted(rows,key=lambda x:x["date"],reverse=True):
        if game["id"] in seen or game["date"]>=now or not game["complete"] or game["bad"]:continue
        seen.add(game["id"])
        for team,opp in (game["teams"],game["teams"][::-1]):
            a,b=team["score"],opp["score"]
            if not individual and (a is None or b is None):continue
            if individual:
                if team["winner"] is True and opp["winner"] is not True:result=1.
                elif opp["winner"] is True and team["winner"] is not True:result=0.
                else:continue
                margin=None
            else:
                result=1. if a>b else 0. if a<b else .5
                margin=a-b
            history[team["id"]].append({"id":game["id"],"event_id":game["event_id"],"date":game["date"],"name":team["name"],
                "opp_id":opp["id"],"opp":opp["name"],"result":result,"scored":a,"allowed":b,"margin":margin,
                "home":None if game["neutral"] else team["home"],"surface":game["surface"],"sets":game.get("sets"),"city":game.get("city","")})
    return history

def matching_game(event,rows,route_key,now):
    t=instant(event.get("commence_time"))
    if not t or t<=now:return None
    a,b=event.get("home_team"),event.get("away_team")
    individual=route_key.startswith("tennis") or route_key.startswith("mma")
    def exact(name,team):
        return clean(name)==clean(team["name"]) if individual else any(league_same(name,x,route_key) for x in [team["name"],*team["aliases"]])
    matches=[]
    for g in rows:
        if g["bad"] or g.get("state")!="pre" or abs((t-g["date"]).total_seconds())>90*60:continue
        x,y=g["teams"]
        if (exact(a,x) and exact(b,y)) or (exact(a,y) and exact(b,x)):matches.append(g)
    return matches[0] if len(matches)==1 else None

def ranking(blob):
    rows={}
    for dataset in blob.get("rankings",[]):
        for item in dataset.get("ranks",[]):
            person=item.get("athlete",{}) or item.get("player",{})
            i=str(person.get("id") or item.get("id") or "")
            value=score(item.get("current") or item.get("rank"))
            if i and value and value>0:rows[i]=int(value)
    return rows

def injuries(raw,now,ids):
    age=instant(raw.get("timestamp"))
    if not age or not -600<=(now-age).total_seconds()<=18*3600:return None
    by_id={str(g.get("id","")):g for g in raw.get("injuries",[]) if isinstance(g.get("injuries"),list)}
    if not all(i in by_id for i in ids):return None
    out={}
    for i in ids:
        items=[]
        for r in by_id[i]["injuries"]:
            n=(r.get("athlete") or {}).get("displayName")
            status=r.get("status")
            if not n or not status:return None
            allowed=("out","injured reserve","injury reserve","long term injured reserve","suspended","injured list","il","active","available","probable",
                     "day to day","questionable","doubtful","game time decision","out for season","10 day il","15 day il","60 day il","7 day il")
            if clean(status) not in allowed:return None
            items.append({"player":n,"status":str(status),"date":r.get("date")})
        out[i]=items
    return {"at":age,"teams":out}

def availability_news(raw,names,now):
    # Positive confirmation is required for both athletes. Absence of a story isn't clearance.
    green={};red=set()
    for a in raw.get("articles",[]):
        when=instant(a.get("lastModified") or a.get("published"))
        link=((a.get("links") or {}).get("web") or {}).get("href","")
        if not when or not -600<=(now-when).total_seconds()<=36*3600 or not link.startswith("https://www.espn.com/"):continue
        for sentence in [a.get("headline",""),*re.split(r"[.!?]",str(a.get("description","")))]:
            line=clean(sentence)
            mentioned=[n for n in names if re.search(r"\b"+re.escape(clean(n))+r"\b",line)]
            if not mentioned:continue
            negative=re.search(r"\b(withdraw\w*|retire\w*|injur\w*|doubtful|questionable|ruled out|not cleared|not fit|not medically cleared)\b",line)
            positive=re.search(r"\b(medically cleared|cleared to play|cleared to compete|cleared to fight|confirmed fit)\b",line)
            if negative:
                for n in mentioned:red.add(n)
            if positive and not negative and len(mentioned)==1:green[mentioned[0]]=link
    return green if all(n in green and n not in red for n in names) else None

class ESPN:
    def __init__(self,request=get_json):
        self.request=request
        self.used={}
    def get(self,path,endpoint,**query):
        endpoint_url=ESPN_BASE+path+"/"+endpoint
        u=url(path,endpoint,**query);key=(endpoint_url,tuple(sorted(query.items())))
        if key not in self.used:
            try:
                data,_=self.request(endpoint_url,**query)
                self.used[key]=data if isinstance(data,dict) else {}
            except (OSError,ValueError,TypeError,KeyError):self.used[key]={}
        return self.used[key],u

    def gather(self,path,now,individual,lookback=None,season=None):
        local=now.astimezone(EASTERN).date()
        def fmt(day):return day.strftime("%Y%m%d")
        if not individual:
            roster,source=self.get(path,"teams",limit=100)
            try:
                ids=list(dict.fromkeys(str(x["team"]["id"]) for sp in roster["sports"] for lg in sp["leagues"] for x in lg["teams"]))
            except (KeyError,TypeError):ids=[]
            ids=[i for i in ids if re.fullmatch(r"[0-9]{1,8}",i)][:36]
            if not ids:return {},source,0,0
            season=season or (local.year+int(local.month>=9) if path in ("basketball/nba","hockey/nhl") else local.year)
            def schedule(tid):
                data,_=self.get(path,"teams/"+tid+"/schedule",season=season)
                if not data.get("events") and path.startswith("soccer/"):
                    data,_=self.get(path,"teams/"+tid+"/schedule")
                return data
            with ThreadPoolExecutor(max_workers=7) as pool:
                results=list(pool.map(schedule,ids))
            rows=[g for raw in results for g in normalized(raw)]
            return past(rows,now),source,sum(bool(x.get("events")) for x in results),len(ids)
        length=lookback or (126 if individual=="tennis" else 365)
        chunk=28
        periods=[];start=local-timedelta(days=length)
        while start<local:
            end=min(start+timedelta(days=chunk-1),local-timedelta(days=1))
            periods.append(fmt(start)+"-"+fmt(end));start=end+timedelta(days=1)
        def part(d):return self.get(path,"scoreboard",dates=d,limit=50)
        with ThreadPoolExecutor(max_workers=6) as pool:
            samples=list(pool.map(part,periods))
        rows=[]
        for data,_ in samples:rows.extend(normalized(data,individual))
        source=url(path,"scoreboard",dates=periods[-1],limit=50)
        return past(rows,now,individual=True),source,sum(bool(x.get("events")) for x,_ in samples),len(periods)
