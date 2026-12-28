import json
import os
import time
from datetime import datetime, timezone

from providers import fmp, yahoo
from scoring import score_company

PROVIDERS = {
    "yahoo": yahoo,
    "fmp": fmp,
}

def main():
    with open("watchlist.json", "r", encoding="utf-8") as f:
        config = json.load(f)

    provider_name = config.get("provider", "yahoo")
    provider = PROVIDERS[provider_name]
    market_pe = provider.get_market_pe(config.get("benchmark", "SPY"))
    profiles_map = config.get("profiles", {})

    cards = []
    for symbol in config["tickers"]:
        try:
            raw = provider.fetch_stock_data(symbol)
            profile = profiles_map.get(symbol, {})
            cards.append(score_company(raw, market_pe, profile=profile))
            time.sleep(2)
        except Exception as e:
            print(f"Помилка обробки {symbol}: {e}")

    os.makedirs("data", exist_ok=True)
    output = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "provider": provider_name,
        "benchmark_pe": round(market_pe, 2),
        "cards": cards,
    }

    with open("data/cards.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
