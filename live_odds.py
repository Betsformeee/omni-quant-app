"""Bookmaker consensus; never shares credentials with non-Odds API hosts."""
from collections import defaultdict
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from statistics import median
import re
from config import ODDS, ODDS_API_KEY, SHARP_BOOKS, EASTERN
from health_check import get_json
from math_and_devig import devig,american_probability
from cross_exchange_arb import norm

REQUESTED=("basketball_nba","icehockey_nhl","americanfootball_nfl","soccer_epl","tennis_atp","mma_mixed_martial_arts")
MARKETS={
 "basketball_nba":{"points":"player_points","rebounds":"player_rebounds","assists":"player_assists","3 pt made":"player_threes","three pointers made":"player_threes","steals":"player_steals","blocks":"player_blocks","points rebounds assists":"player_points_rebounds_assists","pts rebs asts":"player_points_rebounds_assists","turnovers":"player_turnovers","points rebounds":"player_points_rebounds","points assists":"player_points_assists","rebounds assists":"player_rebounds_assists"},
 "icehockey_nhl":{"shots on goal":"player_shots_on_goal","shots":"player_shots_on_goal","points":"player_points","goals":"player_goals","assists":"player_assists","saves":"player_total_saves"},
 "americanfootball_nfl":{"pass yards":"player_pass_yds","passing yards":"player_pass_yds","rush yards":"player_rush_yds","rushing yards":"player_rush_yds","receiving yards":"player_reception_yds","receptions":"player_receptions","passing tds":"player_pass_tds"},
}
LEAGUES={"nba":"basketball_nba","basketball nba":"basketball_nba","nhl":"icehockey_nhl","nfl":"americanfootball_nfl","epl":"soccer_epl","premier league":"soccer_epl","tennis":"tennis_atp","mma":"mma_mixed_martial_arts","ufc":"mma_mixed_martial_arts"}
ALIASES={"los angeles l":"los angeles lakers","los angeles c":"los angeles clippers","los angeles r":"los angeles rams","los angeles a":"los angeles angels",
 "los angeles chargers":"los angeles chargers","la clippers":"los angeles clippers","la lakers":"los angeles lakers","oklahoma city":"oklahoma city thunder",
 "ny knicks":"new york knicks","ny rangers":"new york rangers","ny islanders":"new york islanders","ny jets":"new york jets","ny giants":"new york giants",
 "man utd":"manchester united","man united":"manchester united","man city":"manchester city","tottenham":"tottenham hotspur","wolves":"wolverhampton wanderers",
 "brighton":"brighton and hove albion","nottingham forest":"nottingham forest","newcastle":"newcastle united","west ham":"west ham united","psg":"paris saint germain"}

TEAM_ALIASES={
 "basketball_nba":"Atlanta:Hawks|Boston:Celtics|Brooklyn:Nets|Charlotte:Hornets|Chicago:Bulls|Cleveland:Cavaliers|Dallas:Mavericks|Denver:Nuggets|Detroit:Pistons|Golden State:Warriors|Houston:Rockets|Indiana:Pacers|Los Angeles C:Clippers|Los Angeles L:Lakers|Memphis:Grizzlies|Miami:Heat|Milwaukee:Bucks|Minnesota:Timberwolves|New Orleans:Pelicans|New York:Knicks|Oklahoma City:Thunder|Orlando:Magic|Philadelphia:76ers|Phoenix:Suns|Portland:Trail Blazers|Sacramento:Kings|San Antonio:Spurs|Toronto:Raptors|Utah:Jazz|Washington:Wizards",
 "icehockey_nhl":"Anaheim:Ducks|Boston:Bruins|Buffalo:Sabres|Calgary:Flames|Carolina:Hurricanes|Chicago:Blackhawks|Colorado:Avalanche|Columbus:Blue Jackets|Dallas:Stars|Detroit:Red Wings|Edmonton:Oilers|Florida:Panthers|Los Angeles:Kings|Minnesota:Wild|Montreal:Canadiens|Nashville:Predators|New Jersey:Devils|NY Islanders:Islanders|NY Rangers:Rangers|Ottawa:Senators|Philadelphia:Flyers|Pittsburgh:Penguins|San Jose:Sharks|Seattle:Kraken|St Louis:Blues|Tampa Bay:Lightning|Toronto:Maple Leafs|Utah:Mammoth|Vancouver:Canucks|Vegas:Golden Knights|Washington:Capitals|Winnipeg:Jets",
 "americanfootball_nfl":"Arizona:Cardinals|Atlanta:Falcons|Baltimore:Ravens|Buffalo:Bills|Carolina:Panthers|Chicago:Bears|Cincinnati:Bengals|Cleveland:Browns|Dallas:Cowboys|Denver:Broncos|Detroit:Lions|Green Bay:Packers|Houston:Texans|Indianapolis:Colts|Jacksonville:Jaguars|Kansas City:Chiefs|Las Vegas:Raiders|Los Angeles C:Chargers|Los Angeles R:Rams|Miami:Dolphins|Minnesota:Vikings|New England:Patriots|New Orleans:Saints|NY Giants:Giants|NY Jets:Jets|Philadelphia:Eagles|Pittsburgh:Steelers|San Francisco:49ers|Seattle:Seahawks|Tampa Bay:Buccaneers|Tennessee:Titans|Washington:Commanders"}
def league_name(s,sport):
    value=slug(s)
    for pair in TEAM_ALIASES.get(sport,"").split("|"):
        if ":" not in pair:continue
        place,team=pair.split(":")
        if value in (norm(place),norm(team),slug(place+" "+team)) or norm(s)==norm(place):return norm(team)
    return value

def league_same(a,b,sport):
    return same(league_name(a,sport),league_name(b,sport))

def instant(s):
    try:
        d=datetime.fromisoformat(str(s).replace("Z","+00:00"))
        return d if d.tzinfo else None
    except ValueError:return None

def slug(s):
    s=norm(s)
    return ALIASES.get(s,s)

def same(a,b):
    a,b=slug(a),slug(b)
    if not a or not b:return False
    if a==b:return True
    if a in ("los angeles","new york","la","ny","united","city"):return False
    if b in ("los angeles","new york","la","ny","united","city"):return False
    x,y=sorted((a,b),key=len)
    return bool(re.search(r"(?<!\w)"+re.escape(x)+r"(?!\w)",y))

def candidate_event(events, names, when, sport=None, day=None):
    if len(names)!=2 or (when is None and day is None):return None
    out=[]
    for event in events:
        s=event.get("sport_key")
        if sport and s!=sport and not (sport in ("tennis_atp","tennis_wta") and str(s).startswith(sport+"_")):continue
        t=instant(event.get("commence_time"))
        if not t:continue
        if when and abs((t-when).total_seconds())>2*3600:continue
        if day and t.astimezone(EASTERN).date()!=day:continue
        home,away=event["home_team"],event["away_team"]
        if ((league_same(names[0],home,s) and league_same(names[1],away,s)) or
            (league_same(names[0],away,s) and league_same(names[1],home,s))):out.append(event)
    return out[0] if len(out)==1 else None

def summary(event,market="h2h",player=None,line=None):
    expected={event["home_team"],event["away_team"]}
    if event.get("sport_key")=="soccer_epl":expected.add("Draw")
    if player is not None:expected={"Over","Under"}
    store=defaultdict(list);books=[]
    for book in event.get("bookmakers",[]):
        if book.get("key") not in SHARP_BOOKS:continue
        for m in book.get("markets",[]):
            if m.get("key")!=market:continue
            selected={}
            for o in m.get("outcomes",[]):
                if player is not None:
                    if norm(o.get("description",""))!=norm(player):continue
                    try:
                        if float(o.get("point"))!=float(line):continue
                    except (ValueError,TypeError):continue
                if o["name"] in expected:selected[o["name"]]=o["price"]
            if set(selected)!=expected:continue
            try:p=devig([american_probability(v) for v in selected.values()])
            except ValueError:continue
            for name,(prob,odd) in zip(selected,zip(p,selected.values())):store[name].append((prob,odd))
            books.append(book["key"]);break
    if len(set(books))<2:return None
    f={k:median(x[0] for x in v) for k,v in store.items()}
    return {"fair":{k:v/sum(f.values()) for k,v in f.items()},
            "odds":{k:median(x[1] for x in v) for k,v in store.items()},"books":sorted(set(books))}

def load_events(now,request=get_json):
    if not ODDS_API_KEY:return [],["The Odds API key not configured."]
    note=[];sports=list(REQUESTED)
    try:
        catalog,_=request(ODDS+"/sports",apiKey=ODDS_API_KEY)
        active={o["key"] for o in catalog if o.get("active",True)}
        if "tennis_atp" not in active:
            sports.remove("tennis_atp")
            tennis=sorted(k for k in active if k.startswith("tennis_atp_") and "winner" not in k)[:6]
            sports+=tennis
            if not tennis:note.append("No active ATP tournament in The Odds API catalog.")
        inactive=[k for k in sports if k not in active]
        for k in inactive:note.append(f"{k} not active in The Odds API catalog.")
        sports=[k for k in sports if k in active]
    except (OSError,ValueError,KeyError) as exc:note.append("Sports catalog unavailable: "+type(exc).__name__)
    stop=(now.astimezone(EASTERN).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1))
    from datetime import timezone
    def fmt(d):return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    def fetch(k):
        try:
            data,h=request(f"{ODDS}/sports/{k}/odds",apiKey=ODDS_API_KEY,bookmakers=",".join(SHARP_BOOKS),
                           markets="h2h",oddsFormat="american",commenceTimeFrom=fmt(now),
                           commenceTimeTo=fmt(stop))
            return data,f"{k}: {len(data)} upcoming event(s); quota remaining {h.get('x-requests-remaining','unknown')}."
        except (OSError,ValueError) as exc:
            code=getattr(getattr(exc,"response",None),"status_code",None)
            return [],f"{k} unavailable ({code or type(exc).__name__})."
    out=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows,n in pool.map(fetch,sports):out.extend(rows);note.append(n)
    return out,note

def grade_props(rows,events,request=get_json,max_calls=12):
    if not ODDS_API_KEY:return rows,0
    cache={};hits=0
    by_id={e["id"]:e for e in events}
    for row in rows:
        sport=row.get("odds_sport") or LEAGUES.get(norm(row.get("sport","")))
        mk=row.get("odds_market") or MARKETS.get(sport,{}).get(norm(row.get("stat","")))
        event=by_id.get(row.get("event_id"))
        if event is None and row.get("home_team") and row.get("away_team"):
            event=candidate_event(events,[row["home_team"],row["away_team"]],instant(row.get("commence_time")),sport)
        if not mk or event is None or not sport or event["sport_key"]!=sport:continue
        if not all(re.fullmatch(r"[A-Za-z0-9_-]+",str(x)) for x in (sport,mk,event["id"])):continue
        key=(sport,event["id"],mk)
        if key not in cache:
            if len(cache)>=max_calls:continue
            try:
                board,_=request(f"{ODDS}/sports/{sport}/events/{event['id']}/odds",apiKey=ODDS_API_KEY,
                    bookmakers=",".join(SHARP_BOOKS),markets=mk,oddsFormat="american")
                cache[key]={**event,**board}
            except (OSError,ValueError):cache[key]=None
        if not cache[key]:continue
        s=summary(cache[key],mk,row.get("player"),row.get("line"))
        side=str(row.get("side","")).title()
        if s and side in s["fair"]:
            row.update(sharp_fair=s["fair"][side],book_odds=s["odds"][side],book_line=row["line"],sharp_books=s["books"])
            hits+=1
    return rows,hits
