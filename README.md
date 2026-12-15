# Omni DFS Prediction Syndicate

A **read-only research prototype** for Kalshi, Polymarket, PrizePicks and Underdog. It generates modeled projections, price and liquidity checks, draft alert payloads, a recommendation ledger, and Markdown/HTML reports. It **never** submits orders, places wagers, moves money or auto-publishes a report. Nothing in the demo is a current opportunity.

## Install and run

Python 3.11–3.13, preferably 3.12. In an extracted folder:

```sh
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows CMD: .venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python run_syndicate.py
python -m unittest discover -s tests -v
```

Double-click **RUN_DAILY.bat** on Windows or **RUN_DAILY.command** on macOS to repeat the demo. On Mac, if needed, run `chmod +x *.command` once. The launchers use project-local Python when present and fall back to the system interpreter. The default run prints `demo/CHATGPT_DAILY_PAYLOAD.txt` and writes two dated reports plus `demo/syndicate_ledger.csv`. Live output is separate. To get a fresh run without altering included sample output, use `python run_syndicate.py --output my_run`.

## Live data and review

Start with `python health_check.py --live`. Then copy the relevant templates from `examples/` into the project root. Fill them with independently reviewed data:

- **market_models.csv**: one row per exchange contract. Use the Kalshi ticker or the Polymarket condition ID. Supply a fair YES probability grounded in your model or correctly matched no-vig prices. Supply verified fee parameters for that exact market and size; missing fees block an after-fee edge and cross-venue flag. `event_key` and `rules_key` are your own shared IDs, entered only after verifying event, cutoff, resolution source and void/settlement rules independently. Pair one YES on one exchange with one NO on the other at **the same share count**. Even matched spreads are not risk-free: both legs can move, partially fill or settle differently. Fuzzy matches are review only.
- **dfs_models.csv**: manual modeled PrizePicks lines or model data joined to fetched projection IDs by exact ID plus `:OVER`/`:UNDER`. Supply `mean` and negative-binomial `shape` estimated for the player/stat; same-game inputs may share a `game` and appropriately related legs a `group`. `player_id` and `game_id` enable supported NBA grading. No model is fabricated for real players. Live recommendations use verified fractional/half-point lines; unsupported push/DNP terms remain pending.
- **underdog_board.csv**: same schema, using manually exported or otherwise authorized board data. The included fallback slate is deliberately synthetic and appears only in demo mode. Use the same team/game IDs consistently.
- **payouts.json**: confirm the current operator terms and actual gross multipliers (including returned principal). Map platform to format label, then to `[size, {"hits": gross}]` or `{"size": 5, "gross_by_hits": {"5": 10, "4": 2}, "approved_promo_ids": ["<exact ID>"]}`. Values shown here illustrate schema only. Live promo IDs require opt-in per format; do not reuse a standard table for custom entries. Demon/Goblin/Scorcher variants may be priced with `break_even(multiplier, n)`; the automatic slip builder does **not** assume those variants use standard payout tables. The constants in config are user-supplied reference thresholds, not verified operator terms.
- **settlements.csv**: reviewed recommendation ID, W/L/P and profit units. Import with `python auto_grader.py --live --date YYYY-MM-DD --settlements settlements.csv` for venue/sport outcomes not supported by automatic grading. Pushes/voids and unsupported props remain ungraded unless explicitly verified. A partial payout below the entry cost is a net loss. Reports are hypothetical performance on recommended entries, not verified customer returns or actual P&L.

Set `ODDS_API_KEY` in the environment only if you want exact-match player prop consensus from The Odds API. For matched rows supply `event_id`, `odds_sport` and `odds_market`. The health check reads the reported quota header when available. No credentials belong in the archive. Windows CMD uses `set "NAME=value"`; Bash uses `export NAME='value'`.

```sh
python run_syndicate.py --live
# Opt in only if you're authorized to access this endpoint:
python run_syndicate.py --live --prizepicks
python auto_grader.py --live
```

Missing or blocked feeds do not swap in demo data. Live cross-exchange discovery is guided by the contract CSV. The model isn't calibrated with full live sport histories, and the news/line-lag indicator is a heuristic, not a live news service. The `stealth_account_protector.py` filename is retained from the spec; it rounds **down** for budget discipline and flags platform concentration, not to evade platform limits.

### Alerts and monitor

Create your own private alert destination. Set `DISCORD_WEBHOOK_URL` or both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`, then explicitly add `--send-alerts`. Never send another person's credentials or publish unreviewed picks. Successful alerts are deduplicated per sink. Launchers take flags on the command line; to enable delivery use:

```sh
python run_syndicate.py --live --monitor --send-alerts
```

**START_AUTO_MONITOR** runs in the foreground, checking every 10 minutes only between 4:00 and 10:30 p.m. Eastern (including DST); Ctrl+C stops it. Add `--prizepicks` only for the opt-in endpoint. **GRADE_YESTERDAY** defaults to demo grading, and accepts `--live`. This package does not schedule cloud jobs on its own.

### Model, sizing and execution assumptions

The model samples correlated negative-binomial counts, not independent binary legs. Sharp line urgency and estimated probability are separate. Kalshi uses cent-ceiling fees with per-market supplied rates; Polymarket uses a supplied per-share fee and shows ask-book VWAP at $250/$500/$1,000 when depth suffices. A resting price ceiling is a research estimate, not a guarantee of a fill. If you decide to act, review venue eligibility, current spread/depth, rule text, exact fees, order type and max loss on the exchange yourself. Do not treat matched spreads, middles or promotions as guaranteed returns. Quarter-Kelly is capped at 2.5 units, rounds down, and the shield halves the cap/sizing and raises the edge hurdle at −5 daily units. In this build the ledger tracks recommendations, not an actual account balance.

## Reference endpoints

- [Kalshi API docs](https://docs.kalshi.com/) and [fee information](https://help.kalshi.com/en/articles/19008082-fees)
- [Polymarket API docs](https://docs.polymarket.com/)
- [The Odds API v4](https://the-odds-api.com/liveapi/guides/v4/index.html)

This is not an institutional execution or independently validated performance system.

## Live sportsbook consensus and direct exchange comparison

`python run_syndicate.py --live --prizepicks` fetches tonight's pre-game moneylines from The Odds API for NBA, NHL, NFL, EPL, MMA and active ATP tournaments. ATP uses the provider's current tournament-specific keys. Fees, exact fixture/outcome mapping and exchange depth are checked before an immediate modeled edge is reported. Draw-inclusive EPL consensus uses all three prices and requires regulation-compatible settlement. Retirement/no-contest-sensitive contracts are discovered but not automatically given an edge if equivalence is unverified. "Model edge" here describes agreement with bookmaker consensus, not an independent forecast or a guarantee.

For DFS, a board plus a verified payout table is still needed. Supply `event_id` from The Odds API or the two teams and a time so the code can identify the exact event; supply `odds_market` for props not in the supported automatic label map. The matcher requires the same player, exact line, both sides and at least two books. The result scores each matched line and can provide a marginal probability to the simulator. It never infers a payout from the odds. PrizePicks may reject public board access; a verified manual board can then be used via `--dfs-models` without `--prizepicks`. Underdog remains CSV-supplied. The live mode uses a capped batch of prop calls to limit quota consumption.

Kalshi and Polymarket also have a separate, bounded public matching pass that does not need an Odds API key or modeled probability. It compares exact normalized propositions with nearby dates, or matching scheduled moneyline fixtures and outcome identity. Same share count, order-book depth and fee estimates are required before a low combined cost appears. Public matches are review-only unless matching settlement rules and equivalence were independently verified and supplied; matching headings do not prove arbitrage. Discovery is not exhaustive. Direct matching and prop cases have regression coverage.

Keep the Odds API key in the `ODDS_API_KEY` environment variable; no key is bundled.

## Mobile Syndicate Terminal

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1
```

Or open **RUN_DASHBOARD.bat** (Windows) or **RUN_DASHBOARD.command** (macOS). No dashboard is publicly hosted. For your phone, use a trusted private network or authenticated private deployment; the default loopback URL does not open from a different device. Only expose the service on a network if you control access to it.

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill in your key **locally**, or set the environment variable. The app uses Streamlit Secrets first, then the environment, then the config value. The key is passed to the scanner process and is not written to snapshots or this archive.

1. **Exchange:** select bankroll, state context and edge floor, then tap **RUN LIVE MARKET SCAN**. State selection is informational, not location verification. At-price edges use the selected floor. The maker card gives the highest whole-cent resting price below the observed ask where the after-fee edge still reaches +3.5 percentage points. Recheck fees and quotes before acting. The exchange card shows unrounded model sizing in units; the recorded recommendation budget rounds down.
2. **DFS Slips:** upload a UTF-8 CSV using `examples/dfs_models.csv` or attach a PNG/JPEG and manually confirm lines. With local [Tesseract](https://tesseract-ocr.github.io/), the OCR button extracts text for review; it never enters a line by itself. Load verified operator payouts as JSON and rerun the scan. Missing lines, probabilities or payout schedules are not invented.
3. **ROI & Ledger:** **Auto-Grade Yesterday** checks supported public settlements and refreshes the model-performance ledger. Unsupported outcomes stay pending. The display doesn't show money won or lost in an actual betting account. If the root already has `syndicate_ledger.csv`, use that folder; otherwise use `live_run/`. Set `SYNDICATE_DATA_DIR` to override.

**Preview with demo data** shows synthetic samples separately from live analysis and grading. Live scans can consume API quota. See `VERIFICATION.md` for tested coverage.
