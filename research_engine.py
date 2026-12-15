"""Two independent evidence gates. Only this module creates live research picks."""
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from itertools import combinations
from statistics import mean,median
from math import tanh
from typing import NamedTuple

from config import EASTERN
from live_odds import instant,league_same
from sports_sources import (ESPN,route,clean,normalized,matching_game,injuries,ranking,availability_news,
                            score,OFFICIAL_SURFACES,url)
from sharp_research import (odds_slate,agreement,props,common_proposals,PROP_MARKETS,BOOK_NAMES)

class Fail(Exception):pass

def check(cond,why):
    if not cond:raise Fail(why)

def form(rows):
    w=sum(r["result"]==1 for r in rows);d=sum(r["result"]==.5 for r in rows)
    return f"{w}–{len(rows)-w-d}"+(f"–{d}" if d else "")
def display_recent(rows,limit=5):
    def r(x):
        outcome={1.:"beat",0.:"lost to",.5:"drew with"}[x["result"]]
        scoretext=f" ({x['scored']:g}–{x['allowed']:g})" if x["margin"] is not None else ""
        return f"{outcome} {x['opp']}{scoretext}"
    return "; ".join(r(x) for x in rows[:limit])

def quality(rows,history,required=7,prior_count=5):
    q=[]
    for row in rows:
        earlier=[x["result"] for x in history.get(row["opp_id"],[]) if x["date"]<row["date"]][:prior_count]
        if len(earlier)>=min(3,prior_count):q.append((row["opp"],mean(earlier)))
    check(len(q)>=required,"too little opponent history")
    return mean(p for _,p in q),q

def bound(n):return max(.01,min(.95,n))

def inj_summary(inj,team,opponent):
    check(inj is not None,"fresh availability could not be verified for both teams")
    unconfirmed={"questionable","doubtful","game time decision","day to day","probable"}
    for tid in (team["id"],opponent["id"]):
        check(not any(clean(r["status"]) in unconfirmed for r in inj["teams"][tid]),"at least one listed player is not confirmed")
    def who(t):
        statuses=[r["player"]+" ("+r["status"]+")" for r in inj["teams"][t["id"]] if clean(r["status"]) not in ("active","available")]
        return t["name"]+": "+(", ".join(statuses[:7])+(" + more; open the report" if len(statuses)>7 else "") if statuses else "no names listed on this team report")
    return "Availability report at "+inj["at"].astimezone(EASTERN).strftime("%I:%M %p ET")+". "+who(team)+". "+who(opponent)+"."

def league_defense(history,min_teams):
    ranks=[(key,mean(r["allowed"] for r in data[:10])) for key,data in history.items() if len(data)>=10]
    check(len(ranks)>=min_teams,"league-wide defensive sample was incomplete")
    return {k:(1+sum(other<v-1e-8 for _,other in ranks),v) for k,v in ranks},len(ranks)

def rest_days(game,g):
    return max(0,(game["date"].astimezone(EASTERN).date()-g["date"].astimezone(EASTERN).date()).days-1)

def team_evidence(game,team,opp,history,inj,info):
    _,path,_,scale,min_teams=info
    left,right=history.get(team["id"],[])[:10],history.get(opp["id"],[])[:10]
    check(len(left)==len(right)==10,"fewer than ten completed games per team")
    check(not game["neutral"] and team["home"] in ("home","away") and opp["home"] in ("home","away"),"home or away conditions unconfirmed")
    a=[r for r in history[team["id"]] if r["home"]==team["home"]][:8]
    b=[r for r in history[opp["id"]] if r["home"]==opp["home"]][:8]
    check(min(len(a),len(b))>=3,"not enough matching home and away history")
    q1,qrows1=quality(left,history);q2,qrows2=quality(right,history)
    win=lambda r:mean(x["result"] for x in r)
    marg=lambda r:mean(x["margin"] for x in r)
    w5,w10=win(left[:5])-win(right[:5]),win(left)-win(right)
    split=win(a)-win(b)
    ra,rb=rest_days(game,left[0]),rest_days(game,right[0])
    check(ra+1>=rb,"rest gap worked against the pick")
    rankings,n=league_defense(history,min_teams);d1,da=rankings[team["id"]];d2,db=rankings[opp["id"]]
    adv=(marg(left)-marg(right))/scale;adv5=(marg(left[:5])-marg(right[:5]))/scale
    check(q1>=q2-.15,"recent wins came against substantially weaker teams")
    check(w5>=0 and w10>=.09 and adv>=.26 and adv5>0 and split>=-.12,"recent form, margin and venue did not all back the pick")
    check(d1<=d2+max(2,n//6),"recent defense did not back the pick")
    inj_line=inj_summary(inj,team,opp)
    h=[r for r in history[team["id"]] if r["opp_id"]==opp["id"]][:5]
    check(len(h)<2 or win(h)>=.40,"recent head-to-head record worked against this pick")
    p=bound(.5+.15*w10+.10*w5+.18*tanh(adv)+.07*split+.06*(q1-q2)+.025*min(2,ra-rb))
    quality_example=lambda rows:", ".join(f"{name} ({v:.0%})" for name,v in rows[:3])
    facts=[
      f"Last five: {team['name']} {form(left[:5])}; {opp['name']} {form(right[:5])}. Last ten: {form(left)} vs. {form(right)}. Average scoring margin: {marg(left):+.1f} vs. {marg(right):+.1f} per game.",
      f"{team['name']} recently {display_recent(left)}. {opp['name']} recently {display_recent(right,3)}.",
      f"Recent opponents averaged a {q1:.0%} past-form win share for {team['name']} and {q2:.0%} for {opp['name']}, including {quality_example(qrows1)} vs. {quality_example(qrows2)}.",
      f"{team['name']} {team['home']} record: {form(a)}; {opp['name']} {opp['home']} record: {form(b)}. Full off days: {ra} vs. {rb}"+(" (back-to-back spot)." if min(ra,rb)==0 else "."),
      f"Recent defense: #{d1} and #{d2} of {n} teams with ten games, at {da:.1f} vs. {db:.1f} allowed per game. "
      +(f"Recent meetings: {form(h)} from {team['name']}'s side." if h else "No head-to-head meeting in the fetched game window."),
      inj_line]
    return p,facts

def individual_evidence(game,team,opp,history,ranks,news,kind,now):
    left,right=history.get(team["id"],[])[:10],history.get(opp["id"],[])[:10]
    check(min(len(left),len(right))>=5,"fewer than five completed bouts or matches per player")
    q1,_=quality(left,history,required=3,prior_count=4)
    q2,_=quality(right,history,required=3,prior_count=4)
    w=lambda x:mean(y["result"] for y in x)
    w5,w10=w(left[:5])-w(right[:5]),w(left)-w(right)
    check(w5>=0 and w10>=.14 and q1>=q2-.20,"recent wins or opponent quality did not back a pick")
    name="match" if kind=="tennis" else "fight"
    facts=[
       f"Last five {name}es: {team['name']} {form(left[:5])}; {opp['name']} {form(right[:5])}. Fetched recent record: {form(left)} over {len(left)} vs. {form(right)} over {len(right)}.",
       f"{team['name']} recently {display_recent(left)}. {opp['name']} recently {display_recent(right)}.",
       f"Opponents with enough earlier results averaged {q1:.0%} wins vs. {q2:.0%}. Recent direct meetings: "
       +(form(hh)+" from the pick's side." if (hh:=[r for r in left if r["opp_id"]==opp["id"]]) else "none in this window.")]
    surf_delta=0.
    if kind=="tennis":
        surf=game.get("surface")
        check(bool(surf),"today’s tennis surface could not be confirmed")
        a=[r for r in history[team["id"]] if r["surface"]==surf][:12];b=[r for r in history[opp["id"]] if r["surface"]==surf][:12]
        check(min(len(a),len(b))>=4,"too few verified same-surface results")
        surf_delta=w(a)-w(b)
        check(surf_delta>=.09 and team["id"] in ranks and opp["id"] in ranks,"surface or ranking check did not back this pick")
        check(ranks[team["id"]]<=ranks[opp["id"]]+8,"current rank worked against the pick")
        facts.append(f"{surf} court: {form(a)} vs. {form(b)} in recent verified matches. Current tour ranks: #{ranks[team['id']]} vs. #{ranks[opp['id']]}.")
    names=[team["name"],opp["name"]]
    fit=availability_news(news,names,now)
    check(fit is not None,"fresh positive availability evidence for both athletes was missing")
    facts.append("Recent ESPN reporting explicitly confirmed both athletes were cleared. That is not a guarantee against a late withdrawal.")
    rest1,rest2=rest_days(game,left[0]),rest_days(game,right[0])
    check(rest1+2>=rest2 or kind=="mma","rest gap worked against the pick")
    facts.append(f"Full days since the last completed {name}: {rest1} vs. {rest2}.")
    p=bound(.51+.18*w10+.10*w5+.14*surf_delta+.08*(q1-q2))
    return p,facts,fit

PLAYER_KEYS={
 "player_points":("",("points","pts")), "player_rebounds":("",("rebounds","reb")), "player_assists":("",("assists","ast")),
 "player_threes":("",("threePointFieldGoalsMade-threePointFieldGoalsAttempted","threePointFieldGoalsMade","3pt")),
 "player_shots_on_goal":("",("shotsTotal","shotsOnGoal","shots","sog")), "player_goals":("",("goals","g")),
 "player_pass_yds":("passing",("passingYards","yards","yds")), "player_rush_yds":("rushing",("rushingYards","yards","yds")),
 "player_reception_yds":("receiving",("receivingYards","yards","yds")), "player_receptions":("receiving",("receptions","rec")),
 "pitcher_strikeouts":("pitching",("strikeouts","k","so")), "batter_hits":("batting",("hits","h")),
 "player_shots_on_target":("",("shotsOnTarget","sot")), "player_shots":("",("totalShots","shots","sh"))
}

def numeric(v,combined=False):
    n=score(str(v).split("-")[0] if combined and "-" in str(v) else v)
    if n is None or not 0<=n<=3000:return None
    return n

def find_player_stat(data,tid,name,market):
    cat,labels=PLAYER_KEYS[market]; found={}
    for grp in data.get("boxscore",{}).get("players",[]):
        if str((grp.get("team") or {}).get("id"))!=tid:continue
        for table in grp.get("statistics",[]):
            if cat and cat not in (clean(table.get("name")),clean(table.get("type"))):continue
            headers=[clean(h) for h in (table.get("keys") or table.get("labels") or table.get("names") or [])]
            found_cols=next((headers.index(clean(c)) for c in labels if clean(c) in headers),None)
            if found_cols is None:continue
            for row in table.get("athletes",[]):
                a=row.get("athlete") or {}
                if clean(a.get("displayName"))!=clean(name) or row.get("didNotPlay") is True or not a.get("id"):continue
                vals=row.get("stats") or []
                if len(vals)<=found_cols:continue
                if (mins:=next((i for i,v in enumerate(headers) if v in ("minutes","min")),None)) is not None and len(vals)>mins:
                    if str(vals[mins]).strip() in ("","0","0:00","0.0","-","DNP"):continue
                v=numeric(vals[found_cols],combined=market=="player_threes")
                if v is not None:found[str(a["id"])]=v
    return next(iter(found.items())) if len(found)==1 else None

def find_team_stat(data,tid,market):
    fields={
        "player_points":("points","totalPoints"),"player_rebounds":("totalRebounds","rebounds"),"player_assists":("assists",),
        "player_threes":("threePointFieldGoalsMade","threePointFieldGoalsMade-threePointFieldGoalsAttempted"),
        "player_shots_on_goal":("shotsOnGoal","shotsTotal"),"player_goals":("goals",),
        "player_pass_yds":("netPassingYards","passingYards"),"player_rush_yds":("rushingYards",),
        "player_reception_yds":("netPassingYards","passingYards"),"player_receptions":("completions",),
        "pitcher_strikeouts":("strikeouts","battingStrikeouts"),"batter_hits":("hits",),
        "player_shots_on_target":("shotsOnTarget",),"player_shots":("totalShots","shots")}
    if market=="pitcher_strikeouts":return None  # Offensive strikeouts must not be confused with a pitching aggregate.
    keys={clean(x) for x in fields[market]}
    for g in data.get("boxscore",{}).get("teams",[]):
        if str((g.get("team") or {}).get("id"))!=tid:continue
        for item in g.get("statistics",[]):
            if clean(item.get("name")) in keys or clean(item.get("label")) in keys:
                if (v:=numeric(item.get("displayValue",item.get("value")),combined=market=="player_threes")) is not None:return v
    return None

def prop_evidence(game,player,line,side,market,history,inj,info,feed):
    _,path,_,_,min_teams=info
    check(not game["neutral"] and all(t["home"] in ("home","away") for t in game["teams"]),"prop venue was unconfirmed")
    possible=[]
    def gather(t):
        group=history.get(t["id"],[])[:12]
        def per(g):
            box,link=feed.get(path,"summary",event=g["event_id"]);out=find_player_stat(box,t["id"],player,market)
            return (g,*out,link) if out else None
        with ThreadPoolExecutor(max_workers=6) as pool:
            return [x for x in pool.map(per,group) if x]
    for t in game["teams"]:
        evidence=gather(t)
        if len(evidence)>=10 and len({r[1] for r in evidence})==1:possible.append((t,evidence[:10]))
    check(len(possible)==1,"ten exact player box scores on one team were not verified")
    team,records=possible[0];opp=next(t for t in game["teams"] if t!=team)
    left=[x[2] for x in records]
    same=[x[2] for x in records if x[0]["home"]==team["home"]]
    check(len(same)>=3,"not enough matching home or away player games")
    f=lambda r:mean((x>line) if side=="Over" else (x<line) for x in r)
    check(f(left)>=.7 and f(left[:5])>=.6 and f(same)>=.65,"exact line was not backed by recent box scores and venue")
    q1,qrows=quality([x[0] for x in records],history)
    check(q1>=.30,"opponent-quality sample did not back the prop")
    inj_line=inj_summary(inj,team,opp)
    check(not any(clean(x["player"])==clean(player) and clean(x["status"]) not in ("active","available") for x in inj["teams"][team["id"]]),
          "the player was not cleared by the available injury list")
    hist=history.get(opp["id"],[])[:5]
    check(len(hist)==5,"opponent defensive history was missing")
    if market=="player_points":
        allowed=[g["allowed"] for g in hist]
    else:
        def allowed_for(g):
            box,_=feed.get(path,"summary",event=g["event_id"])
            return find_team_stat(box,g["opp_id"],market)
        with ThreadPoolExecutor(max_workers=5) as ex:allowed=list(ex.map(allowed_for,hist))
    check(all(x is not None for x in allowed),"no same-stat allowance in five opponent box scores")
    same_games=[x[2] for x in records if x[0]["opp_id"]==opp["id"]]
    check(not same_games or f(same_games)>=.5,"head-to-head box scores did not support that side")
    rankings,pool=league_defense(history,min_teams); dr,_=rankings[opp["id"]]
    check((dr>pool/2 if side=="Over" else dr<=pool/2),"opponent’s recent overall defense did not favor the prop")
    ra,rb=rest_days(game,records[0][0]),rest_days(game,hist[0])
    check(ra+1>=rb,"player's team had a rest disadvantage")
    p=bound(.5+.40*(f(left)-.5)+.13*(f(same)-.5)+.08*(f(left[:5])-.5))
    facts=[f"{player}: averaged {mean(left[:5]):.1f} in the last five and {mean(left):.1f} in the last ten. This exact {line:g} line hit in {round(f(left)*10)}/10 and {round(f(same)*len(same))}/{len(same)} matching {team['home']} games.",
           "Latest five box scores: "+", ".join(f"{x[0]['opp']} ({x[2]:g})" for x in records[:5])+".",
           f"Recent opponents averaged {q1:.0%} in earlier games, including "+", ".join(f"{n} ({v:.0%})" for n,v in qrows[:3])+".",
           f"{opp['name']} allowed {mean(allowed):.1f} per game in the corresponding team stat across five games. Overall defense ranked #{dr} of {pool} by scoring allowed; full rest days were {ra} vs. {rb}.",inj_line]
    return team,opp,records[0][1],p,facts,[x[3] for x in records[:5]]

def stake_amount(bankroll,parlay=False):
    # Fixed research budget with no stake increase for stronger labels.
    return int(float(bankroll)*(.0025 if parlay else .005)*100+.00001)/100

def make_pick(event,game,team,opp,side,prob,facts,sharp,sources,bankroll,kind="winner",market=None,line=None,player_id=None,minimum=.015,defer_venue=False):
    check(len(facts)>=5 and len(sources)>=3,"independent sports evidence was incomplete")
    check({b.get("key") for b in sharp.get("books",[])}=={"pinnacle","draftkings","fanduel"},"all three sportsbooks did not agree")
    price=sharp["best"]
    check(prob>.53 and (defer_venue or prob-price["break_even"]>=minimum) and sharp["center"]>=.515,"quoted price did not justify the research signal")
    # Evidence agreement grade, not a calibrated probability or guarantee.
    grade=round(min(9.5,6.0+6.5*(prob-.53)+3.0*max(0.,sharp["center"]-.52)),1)
    pick=(team["name"]+" to win") if kind=="winner" else side
    return {"id":game["id"]+":"+pick,"event_id":event["id"],"espn_id":game["id"],"espn_event":game["event_id"],
            "game_ids":[game["id"]],"sport_key":event["sport_key"],"sport":route(event["sport_key"])[0],
            "matchup":team["name"]+" vs. "+opp["name"],"pick":pick,"kind":kind,"market":market,
            "line":line,"player_id":player_id,"team_id":team["id"],"start":game["date"].isoformat(),
            "confidence":grade,"budget_usd":stake_amount(bankroll),"support":prob,"price":price,"sportsbook_price":price,
            "books":sharp["books"],"facts":facts,"sources":sources}

def apply_exchange_prices(picks,quotes,minimum):
    for p in picks:
        if p["kind"]!="winner" or p["sport"] not in ("NBA","NHL","NFL"):continue
        name=p["pick"].removesuffix(" to win")
        possibles=[]
        for q in quotes:
            if q.get("model_event_id")!=p["event_id"] or not q.get("model_outcome") or q.get("warning"):continue
            if not league_same(name,q["model_outcome"],p["sport_key"]):continue
            # No live league winner comparison without market-specific fee estimate and the exact reviewed outcome.
            cost=q.get("all_in")
            if cost is None or not 0<cost<1 or p["support"]-cost < minimum:continue
            venue=q["platform"]
            if venue not in ("Kalshi","Polymarket"):continue
            possibles.append({"book":venue,"key":venue.lower(),"price":None,"break_even":cost,
                              "display_price":f"{q['price']*100:.1f}¢ + fees","all_in":cost,
                              "url":"https://kalshi.com/" if venue=="Kalshi" else "https://polymarket.com/"})
        if possibles:
            best=min(possibles,key=lambda x:x["break_even"])
            if best["break_even"]+1e-9<p["sportsbook_price"]["break_even"]:p["price"]=best

def ticket(picks,mode,bankroll):
    ordered=sorted(picks,key=lambda x:(-x["support"],-x["confidence"],x["id"]))
    distinct={}
    for x in ordered:
        if x["event_id"] not in distinct:distinct[x["event_id"]]=x
    d=list(distinct.values())
    if not d:return {"title":"Skip today","legs":[],"budget_usd":0.,"why":"No pick passed both the sports research and the three-book check."}
    if len(d)<2:return {"title":"1 Straight Pick","legs":[d[0]],"budget_usd":stake_amount(bankroll),
                        "why":"Only one matchup passed. No second leg was forced."}
    size=2 if mode=="auto" else int(mode)
    if len(d)<size:return {"title":"No verified "+str(size)+"-leg parlay","legs":[d[0]],"budget_usd":stake_amount(bankroll),
                           "why":f"Only {len(d)} separate matchups passed. The card shows the top straight pick rather than adding weaker legs."}
    # For any nested ticket the event 'all legs win' can only shrink when adding a leg.
    # Rank equal-sized groups by a conservative evidence tally, not a claimed joint win rate.
    groups=combinations(d[:16],size)
    def grade(group):
        shared=set.intersection(*(set(b["key"] for b in x["books"]) for x in group))
        if not shared:return (-1.,-1.,-1.)
        return (sum(x["support"] for x in group),min(x["support"] for x in group),sum(x["confidence"] for x in group))
    best=max(groups,key=grade);common=set.intersection(*(set(b["key"] for b in x["books"]) for x in best))
    if not common:return {"title":"1 Straight Pick","legs":[d[0]],"budget_usd":stake_amount(bankroll),"why":"No single provider quoted every leg."}
    dec=lambda p:1+p/100 if p>0 else 1+100/abs(p)
    where=max(sorted(common),key=lambda key:sum(dec(next(b["price"] for b in x["books"] if b["key"]==key)) for x in best))
    return {"title":f"{size}-Leg Parlay","legs":list(best),"budget_usd":stake_amount(bankroll,True),
            "where":BOOK_NAMES[where],
            "why":("Two legs have the highest chance of all hitting among these eligible parlay sizes. Adding a third or fourth can’t improve that chance." if mode=="auto" else
                   f"You selected {size} legs. All are from separate matchups and passed both checks."),
            "price_note":"Each leg has a checked straight price. The combined price and eligibility must be confirmed in the sportsbook."}

def scan(now,selection="All Sports",mode="auto",bankroll=5000.,minimum=.015,board=(),want_props=True,provider=None,request=None,worker=False,require_board=False):
    from health_check import get_json
    request=request or get_json
    api=provider or ESPN(request)
    slate,notes=odds_slate(now,selection,request,include_spreads=worker)
    passed=[];reasons=Counter();contexts={};props_used=0
    from pregame_reads import add_context
    def context(k):
        info=route(k);_,path,_,_,_=info
        if path in contexts:return contexts[path]
        typ="tennis" if path.startswith("tennis/") else "mma" if path=="mma/ufc" else ""
        date=now.astimezone(EASTERN).date()
        fmt=lambda d:d.strftime("%Y%m%d")
        date_query=fmt(date)+"-"+fmt(date+timedelta(days=1)) if typ else fmt(date)
        raw,score_url=api.get(path,"scoreboard",dates=date_query)
        current=list(normalized(raw,typ))
        if not current and typ:
            raw,score_url=api.get(path,"scoreboard",dates=fmt(date))
            current=list(normalized(raw,typ))
        raw_season=next((e.get("season",{}).get("year") for e in raw.get("events",[]) if e.get("season",{}).get("year")),None)
        if current:
            hist,history_url,got,n=api.gather(path,now,typ,season=raw_season)
            from sports_sources import past
            for tid,extra in past(current,now,individual=bool(typ)).items():
                stitched={g["id"]:g for g in hist.get(tid,[])}
                stitched.update({g["id"]:g for g in extra})
                hist[tid]=sorted(stitched.values(),key=lambda g:g["date"],reverse=True)
            notes.append(f"{info[0]} research: {got}/{n} ESPN schedule sources returned events.")
        else:hist={};history_url=score_url
        if typ:
            news,report_url=api.get(path,"news",limit=30)
            rank_raw,rank_url=api.get(path,"rankings") if typ=="tennis" else ({},report_url)
            report={}
        else:
            report,report_url=api.get(path,"injuries");news={};rank_raw={};rank_url=report_url
        contexts[path]=(info,typ,current,hist,score_url,history_url,report,report_url,news,ranking(rank_raw),rank_url)
        return contexts[path]
    def uploaded(event):
        tm=instant(event.get("commence_time"))
        k=event["sport_key"]
        return any(r.get("event_id")==event["id"] or
           (tm and (bt:=instant(r.get("commence_time"))) and abs((bt-tm).total_seconds())<=90*60
            and league_same(r.get("home_team",""),event["home_team"],k)
            and league_same(r.get("away_team",""),event["away_team"],k)) for r in board)
    # Check uploaded matchups first so the prop quota cap does not silently ignore a later manual game.
    for event in sorted(slate,key=lambda x:not uploaded(x)):
        k=event["sport_key"]; info,typ,current,hist,score_url,hist_url,report,report_url,news,ranks,rank_url=context(k)
        game=matching_game(event,current,k,now)
        if not game:
            reasons["no exact upcoming ESPN matchup and start-time match"]+=1; continue
        ids=[x["id"] for x in game["teams"]]
        inj=injuries(report,now,ids) if not typ else None
        for team,opp in (game["teams"],game["teams"][::-1]):
            def name_match(n):return clean(n)==clean(team["name"]) if typ else any(league_same(n,x,k) for x in [team["name"],*team["aliases"]])
            possible=[n for n in (event.get("home_team"),event.get("away_team")) if name_match(n)]
            if len(possible)!=1:
                reasons["unmatched team or athlete identity"]+=1;continue
            sharp=agreement(event,possible[0],now)
            if not sharp:
                reasons["no fresh agreement at Pinnacle, DraftKings and FanDuel"]+=1;continue
            try:
                sources={"Today's matchup":score_url,"Recent official game data via ESPN":hist_url}
                if typ:
                    signal,detail,fit=individual_evidence(game,team,opp,hist,ranks,news,typ,now)
                    if typ=="tennis":
                        sources["Tour rankings"]=rank_url
                        if tour:=OFFICIAL_SURFACES.get(clean(game.get("tournament",""))):sources["Official surface source"]=tour[1]
                    for nn,link in fit.items():sources[f"Availability: {nn}"]=link
                else:
                    signal,detail=team_evidence(game,team,opp,hist,inj,info)
                    sources["ESPN injury report"]=report_url
                    for x in (team,opp):sources[x["name"]+" schedule"]=url(info[1],"teams/"+x["id"]+"/schedule")
                pick=make_pick(event,game,team,opp,"",signal,detail,sharp,sources,bankroll,minimum=minimum,defer_venue=worker)
                if worker:add_context(pick,game,event,team,opp,hist,info,api,typ,inj,now=now)
                passed.append(pick)
            except Fail as e:reasons[str(e)]+=1
        if not want_props or typ or not inj or len(PROP_MARKETS.get(k,{}))==0 or props_used>=3:continue
        if any(len(hist.get(i,[]))<10 for i in ids):continue
        selected=None; available=PROP_MARKETS[k]
        manual=[r for r in board if (r.get("event_id")==event["id"] or (r.get("home_team") and r.get("away_team")
                and (bt:=instant(r.get("commence_time"))) and abs((bt-game["date"]).total_seconds())<=90*60
                and league_same(r["home_team"],event["home_team"],k) and league_same(r["away_team"],event["away_team"],k)))]
        if require_board and not manual:continue
        if manual:
            reverse={clean(v):m for m,v in available.items()};selected=set()
            for r in manual:
                try:
                    market=r.get("odds_market") or reverse.get(clean(r.get("stat")))
                    if market in available:selected.add((market,clean(r["player"]),float(r["line"]),r["side"].title()))
                except (ValueError,TypeError,KeyError):continue
            markets=sorted({m[0] for m in (selected or [])})
            if not markets:
                reasons["uploaded props did not match supported exact markets"]+=1;continue
        else:markets=list(available)[:2]
        if len(markets)>3:markets=markets[:3]
        props_used+=1
        boards=props(event,markets,request)
        if not boards:reasons["same-game player prop books did not return a board"]+=1;continue
        proposals=common_proposals(boards,now,selected)
        if not proposals:reasons["no exact prop line backed by all three books"]+=1
        for market,player,line,side,sharp in proposals[:3]:
            try:
                team,opp,pid,signal,detail,links=prop_evidence(game,player,line,side,market,hist,inj,info,api)
                sources={"Today's matchup":score_url,"ESPN injury report":report_url,
                         **{f"Box score {i+1}":source for i,source in enumerate(links)}}
                tagline=f"{player} {side.lower()} {line:g} {available[market].lower()}"
                passed.append(make_pick(event,game,team,opp,tagline,signal,detail,sharp,sources,bankroll,
                                kind="prop",market=market,line=line,player_id=pid,minimum=minimum,defer_venue=worker))
                passed[-1]["player"]=player
                passed[-1]["direction"]=side
                if worker:add_context(passed[-1],game,event,team,opp,hist,info,api,typ,inj,player,now=now)
            except Fail as e:reasons[str(e)]+=1
    picks=sorted(passed,key=lambda x:(-x["support"],-x["confidence"],x["id"]))
    # Stay with the checked sportsbook quote if an exchange cannot be matched precisely.
    eligible={p["event_id"] for p in picks if p["kind"]=="winner" and p["sport"] in ("NBA","NHL","NFL")}
    if eligible and not worker:
        from live_exchange import scan as exchange_scan
        try:
            ka,poly,_,_=exchange_scan(now,[e for e in slate if e["id"] in eligible],{"kalshi":{},"polymarket":{}},600,minimum,request)
            apply_exchange_prices(picks,ka+poly,minimum)
        except (OSError,KeyError,TypeError,ValueError):
            notes.append("Exchange checkout prices could not be compared; kept the checked sportsbook quotes.")
    return {"schema":2,"mode":"research","updated_at":now.isoformat(timespec="seconds"),"selection":selection,
            "picks":picks,"ticket":ticket(picks,mode,bankroll),"notes":notes,
            "rejected":[[reason,n] for reason,n in reasons.most_common()],"events":len(slate),"props_checked_events":props_used, "_matched_events":[e for e in slate if any(p["event_id"]==e["id"] for p in picks)] if worker else []}
