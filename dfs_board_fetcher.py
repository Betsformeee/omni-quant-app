import csv
from config import *
from health_check import get_json

SPORTS=("NBA","NFL","MLB","NHL","TENNIS","CS2","LOL","VALORANT","SOCCER","MMA")
INPUT_FIELDS=("id","platform","sport","player","stat","line","side","kind","mean","shape","game","group","book_line","book_odds","player_id","game_id","event_id","odds_sport","odds_market","home_team","away_team","commence_time","quote_at")
def fixture():
    rows=[]
    stats={"NBA":("Points","Assists"),"NFL":("Pass Yards","Receiving Yards"),"MLB":("Strikeouts","Hits"),
           "NHL":("Shots","Saves"),"TENNIS":("Aces","Games"),"CS2":("Kills","Rounds"),"LOL":("Kills","Assists"),
           "VALORANT":("Kills","Rounds"),"SOCCER":("Shots","Saves"),"MMA":("Strikes","Takedowns")}
    for platform in ("PrizePicks","Underdog"):
        for i,sport in enumerate(SPORTS):
            for j,stat in enumerate(stats[sport]):
                line=(12.5+2*(i%3)) if j==0 else 8.5
                rows.append(dict(id=f"{platform}-{i}-{j}",platform=platform,sport=sport,player=f"Sample {sport} {j+1}",stat=stat,line=line,
                    side="OVER",kind="promo" if i==0 and j==0 else "standard",mean=line+(4.0 if i==0 and j==0 else 2.4-(i%4)*.38),
                    shape=65,game=f"fixture-{sport}",group=f"{sport}-group",book_line=line+(2 if i%3==0 else .5),book_odds=-150 if i%4==0 else -125))
    return rows

def load_csv(path):
    if not path.exists():return []
    with path.open(newline="",encoding="utf-8-sig") as f:return list(csv.DictReader(f))

def live_prizepicks(request=get_json):
    payload,_=request(PRIZEPICKS,per_page=250,include="new_player,league")
    linked={(x["type"],x["id"]):x.get("attributes",{}) for x in payload.get("included",[])}
    rows=[]
    for x in payload.get("data",[]):
        a=x.get("attributes",{});rel=x.get("relationships",{})
        def lookup(k):
            key=(rel.get(k,{}).get("data") or {})
            return linked.get((key.get("type"),key.get("id")),{})
        player=lookup("new_player");league=lookup("league")
        raw=str(a.get("odds_type","standard")).lower()
        kind="promo" if a.get("flash_sale") is True or raw in ("discounted","promo","taco") else raw if raw in ("demon","goblin") else "standard"
        if a.get("line_score") is None:continue
        for side in ("OVER","UNDER"):
            rows.append(dict(id=x["id"]+":"+side,platform="PrizePicks",sport=league.get("name") or player.get("league",""),
                             player=player.get("display_name",player.get("name","")),stat=a.get("stat_type",""),line=float(a["line_score"]),side=side,
                             kind=kind,game=str(a.get("game_id","")),commence_time=a.get("start_time",""),
                             home_team=a.get("home_team",""),away_team=a.get("away_team","")))
    return rows

def enrich(rows, modeled):
    by_id={x["id"]:x for x in modeled}
    allowed=("mean","shape","group","book_line","book_odds","game","player_id","game_id","event_id","odds_sport","odds_market","home_team","away_team","commence_time","quote_at")
    return [{**x,**{k:by_id[x["id"]][k] for k in allowed if x["id"] in by_id and by_id[x["id"]].get(k) not in ("",None)}} for x in rows]
