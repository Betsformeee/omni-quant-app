# Omni Game Day

A read-only, phone-first sports research dashboard for the `Betsformeee/omni-quant-app` repo. It does not place bets, handle money, publish a site or estimate actual account returns. The optional scheduled worker can send alerts only to a configured private Discord webhook.

## Start

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

On Windows or Mac you can use **RUN_DASHBOARD.bat** or **RUN_DASHBOARD.command** after installing dependencies. For a phone on another device, use a private authenticated deployment or a trusted private network. No site is hosted by this ZIP.

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` on your machine and fill it in privately. Lookup order is Streamlit Secrets, then the `ODDS_API_KEY` environment variable, then the config value. Don't paste your key into a chat or commit it. The example is the only secrets-related file in the archive.

Pick **All Sports**, **Tennis (ATP & WTA)**, **NBA**, **NHL**, **NFL**, **MLB**, **Soccer**, or **MMA**. Choose Auto or a 2-, 3-, or 4-leg ticket. Run today’s research. A saved card expires after 15 minutes or at the start of each event. Phone uploads accept CSV or a screenshot for local text extraction and manual confirmation. The uploader only asks the engine to check an exact line and is not a shortcut around either research requirement.

```sh
python run_syndicate.py --sport "Tennis (ATP & WTA)"
python run_syndicate.py --sport NBA --parlay-size 3
python run_syndicate.py --sport NHL --no-player-props
python -m unittest discover -s tests -v
```

CLI live mode writes the checked card and machine-readable snapshot to the chosen `--output` folder. The dashboard normally uses `live_run/` unless a root ledger already exists; set `SYNDICATE_DATA_DIR` to choose one directory consistently. `python run_syndicate.py --demo` still runs the old, explicitly synthetic exchange/DFS test; the dashboard and the default live mode never show those entries as picks.

## What counts as evidence

- **All picks:** require two independent checks. ESPN/public evidence must support the selection, and Pinnacle, DraftKings, and FanDuel must each agree using fresh, complete quotes on the same market and line. No key, missing record, late odds, ambiguous matchup or incomplete injury verification produces no pick. Scores out of ten describe strength of the available evidence, not calibrated win probabilities.
- **Basketball, hockey, football, baseball and soccer:** team schedule data supplies the last five and ten results, recent opponents, how those opponents had been playing before each result, home/away record, rest and recent scoring defense. The ranking is calculated from games in the fetched window, not a claim about a published full-season rank. Matched injuries must come from a fresh team-covered report. Uncertain availability can disqualify the game; known absences are disclosed, not adjusted away automatically.
- **Tennis:** the Odds API catalog discovers currently listed ATP and WTA tournament keys. ESPN singles histories and tour rankings supply the results and who they played. Surface needs an explicit feed value or a matched title in the small official-surface registry. Both players need positive, recent availability coverage. A missing article is not treated as healthy, and withdrawals, walkovers and retirements are not counted as ordinary completed matches.
- **MMA:** ESPN's UFC feed supplies completed bout history and earlier opponent results. Both fighters require fresh positive availability coverage. Non-UFC cards, thin histories and unresolved no-contest rules can stay unscored.
- **Props:** supported exact markets include NBA points/rebounds/assists/threes, NHL shots/goals, NFL yardage/receptions, MLB hits and selected soccer shots. Some sources don't provide a clean corresponding defensive stat; unsupported combinations (including unverified MMA and tennis props) remain blank. To limit API usage, one scan requests player lines for at most three matchups and checks at most three candidates per matchup. Manual CSV can supply an exact event ID or both team names and a timezone-aware start time. Defensive rankings in a prop card refer to observed team scoring defense; the corresponding team allowance is shown separately.
- **Prices:** compare the three straight sportsbook quotes. For verified NBA/NHL/NFL winners, also check an exchange quote only when the same outcome, pregame timing, depth, estimated fees and compatible available rules are matched. Missing or ambiguous exchange data never gets promoted. Best price is from the sources the scan could check, not the entire market. A parlay card names a common sportsbook but does not invent a combined price or claim it is offered.
- **Size:** Auto uses two distinct matchups when at least two qualify, since adding legs cannot increase the chance that *all* hit. It ranks eligible same-size combinations using the evidence screen, not a made-up joint probability. Manual 3/4 never adds a weaker leg to fill a ticket. One qualifying game means a straight; zero means skip. Suggested amounts are small fixed research budgets and do not imply a safe wager.
- **Results:** reported results are for paper recommendations. Where exact verified rules cannot be graded automatically, entries stay pending. Existing recommendations from the legacy version are not included in the new app’s results.

Public feeds can change and may not have every team, lineup, injury, surface or prop. A blank card is an intentional outcome. No bets, alerts or account actions happen from the dashboard.

## Sources

[The Odds API](https://the-odds-api.com/liveapi/guides/v4/) · [ESPN scores and reports](https://www.espn.com/) · [ATP Tour tournament results](https://www.atptour.com/en/scores/results-archive) · [WTA tournament scores](https://www.wtatennis.com/scores)

## 24/7 scheduled worker and phone feed

This revision includes `.github/workflows/always_on_scanner.yml`. Copy the project files into your repository root, including hidden folders. **Use a private GitHub repository** because the saved data branch includes a paper ledger. The workflow refuses to publish in a public repository. It does not place bets or change a sportsbook account.

1. On the default branch, add Actions secrets **ODDS_API_KEY** and optionally **DISCORD_WEBHOOK_URL** (your own Discord channel's webhook). Enable mobile notifications for that Discord channel. Optionally configure **UNDERDOG_FEED_URL** only if you have authorized access to an HTTPS provider endpoint that gives the documented board/ticket shape. The scanner does not scrape a signed-in board or bypass blocking.
2. Run **Always-on game research → Run workflow** once. A successful run creates or updates a private **scanner-data** branch with only the runtime files. The workflow uses repository Contents write permission for that branch. Do not include the runtime branch's data in the application source. No workflow has been installed on GitHub by the ZIP.
3. For a private Streamlit deployment, set **SCANNER_GITHUB_REPO** (for example `Betsformeee/omni-quant-app`) and **SCANNER_GITHUB_TOKEN** (a fine-grained, read-only Contents token scoped to that private repo) in its secrets. Use the default repo branch for the app source. Local installs can read `worker_data/latest_picks.json` or the folder configured in **SCANNER_DATA_DIR**. The app renders the saved card without launching another scan; while open, it rechecks saved data roughly every 45 seconds. **Refresh Right Now** does a local check. It does not push to GitHub or send alerts.
4. Default schedule: minutes 7, 22, 37 and 52 of every UTC hour, plus on demand. [GitHub can delay or drop scheduled jobs and only runs this schedule on the default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). GitHub Actions minutes and paid odds calls are limited by your plans. Repository variables **ODDS_CREDITS_PER_RUN** (default 9) and **ODDS_MIN_REMAINING** (default 100) bound calls and protect your monthly quota. If your plan is small, set a lower allowance or use manual refresh. The “Auto-Scanning 24/7” label only indicates a recent scheduled file; delayed or stale cards are marked and stale plays are hidden. A fresh fetch may still take time.

```sh
python -m pip install -r requirements.txt
python background_worker.py --output worker_data
python -m streamlit run app.py --server.address 127.0.0.1
```

`background_worker.py` does not send Discord messages without `--send-alerts` and a valid configured webhook. Alerts are for eligible 9.0+ research grades or a material movement confirmed by two saved, matching snapshots. It checks quote freshness, ignores messages to unsupported hosts, and records what it sent. An interrupted run after delivery but before saving can retry an alert. No model score is a guarantee.

### Player lines and real ticket quotes

Underdog requires a source you are authorized to use. A file upload is not an automatic feed. For a CSV use the headers in `examples/underdog_board.csv`: the **exact line ID**, **Odds API event ID**, **player**, **line**, **side**, **market ID** and timezone-aware **quote_at** are required. On a local worker, set **UNDERDOG_BOARD_PATH** and **UNDERDOG_TICKETS_PATH** to fresh files, or use `--board` and `--tickets`. The optional provider endpoint must return a JSON object containing a **board** array (the same fields) and a **tickets** array (the shape below), and use an allowed Underdog hostname. The workflow does not invent an endpoint or log in. Unsupplied, stale, blocked or unsupported feeds leave Underdog blank.

Each ticket item has `platform: "Underdog"`, `format: "all_win"`, an `id`, `leg_ids` (two to five exact board IDs), a provider-quoted `gross_multiplier` (includes returned stake), and an ISO date/time with offset in `quote_at`. A screenshot can be used to transcribe the board after human review, but never proves a ticket payout. The app recommends a parlay only if the exact ticket and every leg were checked and there is a reasonable modeled price cushion. It never assembles a Kalshi/Polymarket cross-app parlay or invents a combined price. The Shortest ticket is preferred in Auto mode; you can request 3–5 legs only if a verified ticket exists.

### Learning and game context

- The worker checks open Kalshi/Polymarket recommendations against their actual published resolutions and tracks paper results. Underdog tickets and ambiguous/unsupported results remain pending or ungraded without a verified settlement. Paper results are not account profits.
- The tuner reviews the last 120 days of settled picks, deduplicated per game and grouping. It looks at both earlier results and a held-back later sample before changing anything. At least 30 settled selections and eight held-back results are required. Positive groups receive at most a small confidence increase; negative groups can only tighten the price filter. It cannot waive a missing injury, matchup, line or price check.
- Pitch, match history and injuries vary by public feed. Tennis surface and recent set counts are shown only when confirmed. Scoring pace is labeled as a scoring average; actual possessions estimates need game-box inputs. A travel note is an observed change of city, not a mileage estimate. A player-usage note requires named absences and enough games on both sides of that split. The NBA 13-point flag needs fresh comparable spreads. The scanner withholds supported picks whenever the required game facts or target-venue price are missing. Coverage is not exhaustive.
- The daily ladder is a $10 / $20 / $40 illustration, not a target or a loss-chasing plan. The calculator assumes two mutually exclusive outcomes that settle on the same terms and shows either outcome before fees; a losing or unmatched second price is not “locked” profit.
