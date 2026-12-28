def fetch_ticker(symbol: str) -> dict:
    raise NotImplementedError(
        "FMP provider is not configured. Set FMP_API_KEY and implement "
        "the FMP endpoint adapter before selecting it in watchlist.json."
    )
