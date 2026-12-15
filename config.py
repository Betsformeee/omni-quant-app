import os
from zoneinfo import ZoneInfo

BANKROLL = 5000.0
KELLY_FRACTION = 0.25
MAX_SLIP_UNITS = 2.5
DAILY_STOP_LOSS_UNITS = -5.0
SIMULATIONS = 25000
PRIZEPICKS_STANDARD_BE = {2: .5774, 3: .5503, 4: .5689, 5: .5425, 6: .5421}
UNDERDOG_STANDARD_BE = {2: .5774, 3: .5503, 4: .5689, 5: .5490}
ENFORCE_FLEX_PRIORITY = True
MIN_PREDICTION_EDGE = .035
MIN_LIQUIDITY_USD = 250.0
# The runner reads this from the process environment; never commit or archive a key.
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "").strip()
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
SHARP_BOOKS = ["pinnacle", "circa", "bookmaker", "betonlineag", "draftkings", "fanduel"]
EASTERN = ZoneInfo("America/New_York")
UNIT_USD = BANKROLL / 100
MAX_SPREAD = .06
TIMEOUT = 8
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
ODDS = "https://api.the-odds-api.com/v4"
PRIZEPICKS = "https://api.prizepicks.com/projections"
