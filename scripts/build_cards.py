import importlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def load_watchlist():
    with (ROOT / "watchlist.json").open("r", encoding="utf-8") as handle:
        return json.load(handle)


def main():
    watchlist = load_watchlist()
    provider_name = watchlist.get("provider", "yahoo")
    provider = importlib.import_module(f"providers.{provider_name}")

    from scoring import score_stock

    cards = []
    errors = []
    for symbol in watchlist.get("tickers", []):
        try:
            cards.append(score_stock(provider.fetch_ticker(symbol)))
        except Exception as exc:
            errors.append({"symbol": symbol, "error": str(exc)})

    output = {
        "provider": provider_name,
        "benchmark": watchlist.get("benchmark", "SPY"),
        "cards": cards,
        "errors": errors,
    }
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "cards.json").open("w", encoding="utf-8") as handle:
        json.dump(output, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    print(
        f"Built {len(cards)} card(s); "
        f"{len(errors)} error(s); provider={provider_name}"
    )


if __name__ == "__main__":
    main()
