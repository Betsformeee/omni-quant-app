# Verification

Tested on December 15, 2026 in the cloud on Python 3.12.16. The five requested packages were present in the test environment (numpy 2.3.5, pandas 2.2.3, scipy 1.17.0, requests 2.34.2, nba_api 1.12.0).

- `python run_syndicate.py`: passed offline end-to-end. The synthetic run generated three exchange cards, 30 slip cards, 24 urgency signals, one cross-venue review, 31 ledger entries, and a Markdown/HTML report and ChatGPT payload. Zero real alerts or wagers.
- `python -m unittest discover -s tests -v`: five tests passed, including offline network isolation, output generation, duplicate ledger suppression, modeled grading, risk shield, quote math, and mocked alert deduplication.
- `python health_check.py --live`: unauthenticated Kalshi and Polymarket market-list endpoints returned successfully. Full live depth/model outputs and performance were not verified.
- `python auto_grader.py`: offline CLI smoke test passed. Model grading was verified with fixture outcomes, not live NBA box scores or exchange settlement.
- macOS shell launchers passed Bash syntax validation. Windows batch files were included but not executed on Windows.
- PrizePicks and Odds API were not verified live (opt-in and credentials respectively); Underdog uses supplied CSV data and live notifications were not sent. This is a research prototype, not a verified live trading/DFS operation.

## Live odds upgrade: December 15, 2026, approximately 3:44 p.m. ET

- Eight tests passed, including exact-line two-book consensus, scheduled fixture mapping, and direct exchange matching without a sportsbook feed.
- Live run completed and priced 34 exchange sides against sportsbook consensus and exchange depth. The Odds API supplied 13 upcoming games (+2 NBA, +11 NHL). No immediate after-fee edge cleared the 3.5-point hurdle.
- Direct comparison found two candidate matches; none could be paired below the $0.985 after-fee threshold at the requested depth. No confirmed cross-exchange arbitrage.
- PrizePicks' public request returned HTTP 403; an Underdog board was not provided. Exact player-prop scoring was verified with test fixtures only. No live DFS picks, wagers, or notifications.
- The actual live output and reports are in `live_run/`. The earlier demo is in `demo/`. API credentials are not in the archive.

## Streamlit dashboard: December 15, 2026

- app.py, dashboard_helpers.py, and run_syndicate.py passed Python syntax checks. Streamlit 1.68 started locally with an HTTP 200 root page and healthy service endpoint.
- Thirteen automated tests passed. Streamlit AppTest exercised the three tabs, edge and bankroll controls, region changes, modeled maker target prices, API-key precedence, real CSV import, and image OCR with Tesseract. Scan and grading button behavior were tested with mocked responses; the offline scanner generated the bundled sample cards and ledger independently.
- No new live betting scan or real-money action was needed to test the dashboard. Browser viewport rendering and physical phones were not verified because a Chromium executable was not available on the test runner. Local OCR is optional.
- No filled-in .streamlit/secrets.toml is included. Use the provided example locally.
