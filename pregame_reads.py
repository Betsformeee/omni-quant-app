"""Observable game context. No current spread, availability or pace is invented."""
from statistics import mean,median
from datetime import timedelta
from sports_sources import clean,score
from live_odds import instant

def last(h,dt,hours):
    return [r for r in h if timedelta(0)<dt-r["date"]<=timedelta(hours=hours)]

def box_stats(api,path,row,team_id):
    data,source=api.get(path,"summary",event=row["event_id"])
    for q in data.get("boxscore",{}).get("teams",[]):
        if str((q.get("team") or {}).get("id"))!=team_id:continue
        raw={clean(x.get("name")):str(x.get("displayValue",x.get("value",""))) for x in q.get("statistics",[])}
        return raw,source
    return {},source

def possessions(raw):
    def n(*xs,attempt=False):
        for name in xs:
            if (k:=clean(name)) in raw:
                v=raw[k]
                return score(v.split("-")[-1] if attempt else v)
        return None
    a=n("fieldGoalsAttempted","fieldGoalsMade-fieldGoalsAttempted",attempt=True)
    b=n("freeThrowsAttempted","freeThrowsMade-freeThrowsAttempted",attempt=True)
    c=n("offensiveRebounds");d=n("totalTurnovers","turnovers")
    if None in (a,b,c,d):return None
    x=a+.44*b-c+d
    return x if 40<x<200 else None

def nba_spread(event,now):
    spread=[]
    for b in event.get("bookmakers",[]):
        if b.get("key") not in ("pinnacle","draftkings","fanduel"):continue
        for mk in b.get("markets",[]):
            if mk.get("key")!="spreads":continue
            stamp=instant(mk.get("last_update") or b.get("last_update"))
            if not stamp or not -60<=(now-stamp).total_seconds()<=15*60:continue
            points=[]
            for o in mk.get("outcomes",[]):
                if o.get("name") not in (event.get("home_team"),event.get("away_team")):continue
                try:points.append(float(o["point"]))
                except (TypeError,KeyError,ValueError):continue
            if len(points)==2 and sum(points)==0:spread.append(abs(points[0]))
    return median(spread) if len(spread)>=2 else None

def role_split(api,path,first,tid,player,market,inj,current_opp):
    from research_engine import find_player_stat
    if not inj:return None
    absent=[r["player"] for r in inj["teams"].get(tid,[]) if clean(r["status"]) in ("out","out for season")]
    if not absent:return None
    target=absent[0]  # One explicitly named absence; no data-dredging across the roster.
    yes=[];no=[]
    for g in first[:16]:
        data,_=api.get(path,"summary",event=g["event_id"])
        result=find_player_stat(data,tid,player,market)
        if not result:continue
        status=None
        for chunk in data.get("boxscore",{}).get("players",[]):
            if str((chunk.get("team") or {}).get("id"))!=tid:continue
            for t in chunk.get("statistics",[]):
                for row in t.get("athletes",[]):
                    if clean((row.get("athlete") or {}).get("displayName"))==clean(target):
                        if row.get("didNotPlay") is True:status=False
                        elif row.get("stats"):status=True
        if status is not None:(yes if status else no).append(result[1])
    if min(len(yes),len(no))<4:return None
    return f"With {target} listed out, I checked games with and without them: {player} averaged {mean(yes):.1f} with them playing ({len(yes)} games) and {mean(no):.1f} in confirmed absences ({len(no)}). That split does not prove the absence caused the change."

def add_context(p,game,event,team,opp,hist,info,api,kind,inj,player=None,now=None):
    home=list(hist.get(team["id"],[]));away=list(hist.get(opp["id"],[]));dt=game["date"]
    angles={"recent_form"}
    if p["kind"]=="prop":angles.add("steady_box_scores")
    if kind=="tennis":
        angles.add("surface_edge")
        for t,rows in ((team,home),(opp,away)):
            profiles=[]
            for s in ("Hard","Clay","Grass"):
                matches=[r for r in rows if r.get("surface")==s]
                if matches:profiles.append(f"{s}: {sum(x['result']==1 for x in matches)}/{len(matches)} wins")
            active=last(rows,dt,72)
            sets=0 if not active else sum(x["sets"] for x in active) if all(x.get("sets") is not None for x in active) else None
            p["facts"].append(f"{t['name']}: "+("; ".join(profiles) if profiles else "no additional confirmed surface splits")+
                    (f". {sets} completed sets in the last 72 hours of the fetched schedule." if sets is not None else ". Set totals were incomplete."))
        p["pace_preview"]="Court type and recent playing load matter more here than who is simply listed as the favorite."
    elif not kind:
        angles.add("opponent_defense")
        h96,a96=len(last(home,dt,96)),len(last(away,dt,96))
        h24,a24=len(last(home,dt,30)),len(last(away,dt,30))
        if a96>=2 and h96<a96:angles.add("rest_edge")
        if h24 or a24:angles.add("short_rest")
        p["facts"].append(f"Before this matchup, {team['name']} played {h96} times in 96 hours and {opp['name']} played {a96}. A team with two prior games in that window is playing its third in four days.")
        cities=[(t["name"],r[0].get("city","")) for t,r in ((team,home),(opp,away)) if r]
        for name,old in cities:
            if old and game.get("city") and clean(old)!=clean(game["city"]):
                angles.add("travel");p["facts"].append(f"{name} last played in {old}; this game is in {game['city']}. Flight time is not known.")
        p["pace_preview"]="Both teams’ recent scoring and defense shape the read. I don’t have a confirmed exact final score."
        if home and away:
            ht=[x["scored"]+x["allowed"] for x in home[:5] if x["scored"] is not None and x["allowed"] is not None]
            at=[x["scored"]+x["allowed"] for x in away[:5] if x["scored"] is not None and x["allowed"] is not None]
            if ht and at:p["facts"].append(f"The last five games averaged {mean(ht):.1f} and {mean(at):.1f} total points or goals. That’s scoring style, not a count of possessions.")
        if info[0]=="NBA":
            pace=[]
            for t,rows in ((team,home),(opp,away)):
                vals=[]
                for g in rows[:5]:
                    raw,link=box_stats(api,info[1],g,t["id"])
                    if (v:=possessions(raw)) is not None:vals.append(v);p["sources"][t["name"]+" possessions box score"]=link
                if len(vals)>=4:pace.append((t["name"],mean(vals)))
            if len(pace)==2:
                p["facts"].append("Recent estimated possessions per game: "+" vs. ".join(f"{a} {b:.1f}" for a,b in pace)+".")
            check=next((instant(x.get("checked_at")) for x in p.get("books",[]) if instant(x.get("checked_at"))),None)
            spread=nba_spread(event,now or check) if (now or check) else None
            p["spread_checked"]=spread is not None
            if spread is not None and spread>=13:
                p["blowout_risk"]=True
                p["facts"].append(f"Books showed a {spread:g}-point gap. Starters may sit early if the game gets out of hand.")
            elif spread is not None:p["facts"].append(f"Books showed a {spread:g}-point gap; the large-margin flag starts at 13.")
            else:p["facts"].append("A fresh, two-book spread wasn't available, so minutes risk was not independently priced.")
        if player and (split:=role_split(api,info[1],home,team["id"],player,p["market"],inj,opp["id"])):
            angles.add("player_role");p["facts"].append(split)
    else:p["pace_preview"]="The recent opponents, fight results and time since each fighter last competed drive this read."
    p["angles"]=sorted(angles)
    p["head_to_head"]=next((x for x in p["facts"] if "Recent meetings" in x or "direct meetings" in x or "Defense" in x),p["facts"][0])
