import yfinance as yf


def fetch_ticker(symbol: str) -> dict:
    ticker = yf.Ticker(symbol)
    info = ticker.info or {}
    history = ticker.history(period="5y", auto_adjust=False)

    if history.empty:
        raise ValueError(f"No historical data returned for {symbol}")

    start_price = float(history["Close"].iloc[0])
    end_price = float(history["Close"].iloc[-1])
    periods = len(history) / 252
    cagr = (end_price / start_price) ** (1 / periods) - 1 if periods > 0 else 0.0

    return {
        "symbol": symbol,
        "name": info.get("longName") or info.get("shortName") or symbol,
        "price": info.get("currentPrice") or info.get("regularMarketPrice") or end_price,
        "market_cap": info.get("marketCap"),
        "pe_ratio": info.get("trailingPE"),
        "forward_pe": info.get("forwardPE"),
        "peg_ratio": info.get("pegRatio"),
        "profit_margins": info.get("profitMargins"),
        "revenue_growth": info.get("revenueGrowth"),
        "earnings_growth": info.get("earningsGrowth"),
        "free_cash_flow": info.get("freeCashflow"),
        "operating_margins": info.get("operatingMargins"),
        "return_on_equity": info.get("returnOnEquity"),
        "debt_to_equity": info.get("debtToEquity"),
        "dividend_yield": info.get("dividendYield"),
        "beta": info.get("beta"),
        "five_year_cagr": cagr,
        "sector": info.get("sector"),
        "industry": info.get("industry"),
    }
