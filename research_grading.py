"""Research-ledger settlement only where the match and final rules are supported."""
from datetime import datetime
from sports_sources import ESPN,route,normalized,clean
from research_engine import find_player_stat

def result(meta,cache):
    key=meta["sport_key"];info=route(key)
    # Tennis retirements, MMA draws and soccer regulation settlement require venue review.
    if not info or key.startswith(("tennis","mma","soccer")):return None
    path=info[1];source=cache.setdefault("research_espn",ESPN())
    from config import EASTERN
    local=datetime.fromisoformat(meta["start"]).astimezone(EASTERN)
    d=local.strftime("%Y%m%d")
    data,_=source.get(path,"scoreboard",dates=d)
    games=[x for x in normalized(data) if x["id"]==meta["espn_id"] and x["complete"] and not x["bad"]]
    if len(games)!=1:return None
    chosen=[x for x in games[0]["teams"] if x["id"]==meta["team_id"]]
    other=[x for x in games[0]["teams"] if x["id"]!=meta["team_id"]]
    if len(chosen)!=1 or len(other)!=1:return None
    if meta["kind"]=="winner":
        a,b=chosen[0]["score"],other[0]["score"]
        if a is None or b is None or a==b:return None
        return a>b
    blob,_=source.get(path,"summary",event=meta["espn_event"])
    v=find_player_stat(blob,meta["team_id"],meta["player"],meta["market"])
    if v is None or v[0]!=meta["player_id"] or v[1]==meta["line"]:return None
    return (v[1]>meta["line"])==(meta["direction"]=="Over")
