"""Today's exact same-market, fresh, three-book agreement; no one-book defaults."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta,timezone
from statistics import median
import re
from config import ODDS,ODDS_API_KEY,EASTERN
from health_check import get_json
from live_odds import instant
from math_and_devig import american_probability,devig
from sports_sources import ROUTES,route,clean
BOOKS=("pinnacle","draftkings","fanduel")
BOOK_NAMES={"pinnacle":"Pinnacle","draftkings":"DraftKings","fanduel":"FanDuel"}
BOOK_LINKS={"pinnacle":"https://www.pinnacle.com/en/","draftkings":"https://sportsbook.draftkings.com/","fanduel":"https://sportsbook.fanduel.com/"}
SOCCER=("soccer_epl","soccer_usa_mls")

def active_sports(catalog,selection):
    keys=sorted({x.get("key","") for x in catalog if x.get("active") is True})
    return [k for k in keys if route(k) and (selection=="All Sports" or route(k)[0]==selection)
            and not k.endswith("_winner") and "doubles" not in k]

def odds_slate(now,selection,request=get_json,key=None,include_spreads=False):
    key=ODDS_API_KEY if key is None else key
    if not key:return [],["No sportsbook key. Add your private key to scan today's odds."]
    try:
        catalog,_=request(ODDS+"/sports",apiKey=key)
        keys=active_sports(catalog,selection)
    except (OSError,TypeError,KeyError,ValueError,AttributeError):
        return [],["Could not read the sportsbook schedule."]
    if not keys:return [],["No active leagues or tournaments were listed for this sport."]
    end=now.astimezone(EASTERN).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)
    fmt=lambda d:d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    def fetch(k):
        try:
            raw,_=request(f"{ODDS}/sports/{k}/odds",apiKey=key,bookmakers=",".join(BOOKS),markets="h2h,spreads" if include_spreads and k=="basketball_nba" else "h2h",
                          oddsFormat="american",commenceTimeFrom=fmt(now),commenceTimeTo=fmt(end))
            rows=[{**e,"sport_key":k} for e in raw if isinstance(e,dict) and (t:=instant(e.get("commence_time"))) and now<t<end]
            return rows,f"{k}: {len(rows)} upcoming matchups today."
        except (OSError,TypeError,KeyError,ValueError):return [],f"{k}: the three-book feed was unavailable."
    results=[];notes=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for rows,note in pool.map(fetch,keys):results.extend(rows);notes.append(note)
    return sorted(results,key=lambda x:x["commence_time"]),notes

def agreement(event,pick,now,market="h2h",player=None,line=None):
    expected={event["home_team"],event["away_team"]} if player is None else {"Over","Under"}
    if player is None and event["sport_key"] in SOCCER:expected.add("Draw")
    if pick not in expected:return None
    records={}
    for book in event.get("bookmakers",[]):
        bk=book.get("key")
        if bk not in BOOKS:continue
        for table in book.get("markets",[]):
            if table.get("key")!=market:continue
            when=instant(table.get("last_update") or book.get("last_update"))
            if not when or not -60<=(now-when).total_seconds()<=15*60:continue
            chosen={}
            for o in table.get("outcomes",[]):
                if o.get("name") not in expected:continue
                if player is not None:
                    if clean(o.get("description"))!=clean(player):continue
                    try:
                        if float(o["point"])!=float(line):continue
                    except (KeyError,ValueError,TypeError):continue
                chosen[o["name"]]=o.get("price")
            if set(chosen)!=expected:continue
            try:
                raw=[american_probability(x) for x in chosen.values()]
                fair=dict(zip(chosen,devig(raw)))
                if not all(float(v).is_integer() for v in chosen.values()):continue
            except (ValueError,TypeError,OverflowError):continue
            # A moneyline team must lead the other team at every book. For props the picked side must exceed half.
            if player is None:
                if fair[pick]<.515 or fair[pick]<max(v for k,v in fair.items() if k!=pick):continue
            elif fair[pick]<.515:continue
            records[bk]={"book":BOOK_NAMES[bk],"key":bk,"price":int(chosen[pick]),"fair":fair[pick],
                         "break_even":american_probability(chosen[pick]),"checked_at":when.isoformat(),"url":BOOK_LINKS[bk]}
            break
    if set(records)!=set(BOOKS):return None
    values=[x["fair"] for x in records.values()]
    if max(values)-min(values)>.12:return None
    return {"best":min(records.values(),key=lambda x:x["break_even"]),"books":list(records.values()),"center":median(values)}

PROP_MARKETS={
 "basketball_nba":{"player_points":"Points","player_rebounds":"Rebounds","player_assists":"Assists","player_threes":"Made threes"},
 "icehockey_nhl":{"player_shots_on_goal":"Shots on goal","player_goals":"Goals"},
 "americanfootball_nfl":{"player_pass_yds":"Passing yards","player_rush_yds":"Rushing yards","player_reception_yds":"Receiving yards","player_receptions":"Receptions"},
 "baseball_mlb":{"pitcher_strikeouts":"Strikeouts","batter_hits":"Hits"},
 "soccer_epl":{"player_shots_on_target":"Shots on target","player_shots":"Shots"},
 "soccer_usa_mls":{"player_shots_on_target":"Shots on target","player_shots":"Shots"}
}
def props(event,markets,request=get_json,key=None):
    key=ODDS_API_KEY if key is None else key
    sport=event["sport_key"]; eid=event["id"]
    if not (key and re.fullmatch(r"[a-zA-Z0-9_-]+",eid)) or not markets:return None
    try:
        data,_=request(f"{ODDS}/sports/{sport}/events/{eid}/odds",apiKey=key,bookmakers=",".join(BOOKS),
                       markets=",".join(markets),oddsFormat="american")
        return {**event,"bookmakers":data["bookmakers"]} if data.get("id")==eid else None
    except (OSError,ValueError,AttributeError,TypeError,KeyError):return None

def common_proposals(event,now,selected=None):
    raw=defaultdict(set)
    for b in event.get("bookmakers",[]):
        if b.get("key") not in BOOKS:continue
        for m in b.get("markets",[]):
            market=m.get("key")
            if market not in PROP_MARKETS.get(event["sport_key"],{}):continue
            for o in m.get("outcomes",[]):
                try:
                    p=float(o["point"]); player=str(o["description"]).strip(); side=str(o["name"])
                    if player and side in ("Over","Under") and 0<=p<=2000 and p%1==.5:
                        raw[market,player,p,side].add(b["key"])
                except (KeyError,ValueError,TypeError):continue
    out=[]
    for (market,player,line,side),books in raw.items():
        if len(books)!=3 or (selected is not None and (market,clean(player),line,side) not in selected):continue
        book=agreement(event,side,now,market,player,line)
        if book:out.append((market,player,line,side,book))
    return sorted(out,key=lambda x:x[-1]["center"],reverse=True)[:12]
