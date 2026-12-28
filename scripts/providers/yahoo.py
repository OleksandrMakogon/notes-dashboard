import yfinance as yf


def get_market_pe(benchmark: str = "SPY") -> float:
    try:
        info = yf.Ticker(benchmark).info or {}
        return float(info.get("forwardPE") or info.get("trailingPE") or 22.0)
    except Exception:
        return 22.0


def fetch_stock_data(symbol: str) -> dict:
    ticker = yf.Ticker(symbol)
    info = ticker.info or {}
    hist = ticker.history(period="1mo")

    if hist.empty:
        raise ValueError(f"Немає історії цін для {symbol}")

    price_now = float(hist["Close"].iloc[-1])
    price_1w = float(hist["Close"].iloc[-6]) if len(hist) >= 6 else float(hist["Close"].iloc[0])
    price_1m = float(hist["Close"].iloc[0])

    sbc = 0.0
    try:
        cf = ticker.cashflow
        if cf is not None and not cf.empty and "Stock Based Compensation" in cf.index:
            val = cf.loc["Stock Based Compensation"].dropna()
            if not val.empty:
                sbc = float(val.iloc[0])
    except Exception:
        sbc = 0.0

    forward_pe = info.get("forwardPE")
    trailing_pe = info.get("trailingPE")
    eps_growth = info.get("earningsGrowth") or info.get("revenueGrowth") or 0.10
    peg = info.get("trailingPegRatio") or info.get("pegRatio")
    if not peg and forward_pe and eps_growth > 0:
        peg = round(forward_pe / (eps_growth * 100), 2)

    return {
        "ticker": symbol,
        "name": info.get("shortName", symbol),
        "sector": info.get("sector", "N/A"),
        "price": round(price_now, 2),
        "change_1w_pct": round((price_now - price_1w) / price_1w * 100, 2),
        "change_1m_pct": round((price_now - price_1m) / price_1m * 100, 2),
        "forward_pe": round(forward_pe, 2) if forward_pe else None,
        "trailing_pe": round(trailing_pe, 2) if trailing_pe else None,
        "peg": round(peg, 2) if peg else None,
        "rev_growth": info.get("revenueGrowth"),
        "eps_growth": eps_growth,
        "gross_margin": info.get("grossMargins"),
        "op_margin": info.get("operatingMargins"),
        "roe": info.get("returnOnEquity"),
        "fcf": info.get("freeCashflow") or 0,
        "sbc": sbc,
        "market_cap": info.get("marketCap") or 1,
        "total_debt": info.get("totalDebt") or 0,
        "total_cash": info.get("totalCash") or 0,
    }
