import os
import requests

BASE_URL = "https://financialmodelingprep.com"


def get_market_pe(benchmark: str = "SPY") -> float:
    return 22.0


def fetch_stock_data(symbol: str) -> dict:
    api_key = os.environ.get("FMP_API_KEY")
    if not api_key:
        raise RuntimeError("Не задано змінну середовища FMP_API_KEY")

    # Приклад запиту профілю компанії в FMP (розширимо при підключенні ключа)
    resp = requests.get(f"{BASE_URL}/profile", params={"symbol": symbol, "apikey": api_key}, timeout=15)
    resp.raise_for_status()
    profile = resp.json()[0]

    return {
        "ticker": symbol,
        "name": profile.get("companyName", symbol),
        "sector": profile.get("sector", "N/A"),
        "price": round(float(profile.get("price", 0)), 2),
        "change_1w_pct": 0.0,
        "change_1m_pct": 0.0,
        "forward_pe": None,
        "trailing_pe": None,
        "peg": None,
        "rev_growth": 0.0,
        "eps_growth": 0.10,
        "gross_margin": 0.0,
        "op_margin": 0.0,
        "roe": 0.0,
        "fcf": 0.0,
        "sbc": 0.0,
        "market_cap": profile.get("marketCap") or 1,
        "total_debt": 0.0,
        "total_cash": 0.0,
    }
