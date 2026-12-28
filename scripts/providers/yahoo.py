import statistics
import yfinance as yf


def _get_series(df, row_names: list[str]) -> list[float]:
    if df is None or df.empty:
        return []
    for name in row_names:
        if name in df.index:
            vals = df.loc[name].dropna().tolist()
            if vals:
                return [float(v) for v in vals]  # від найновішого року до старішого
    return []


def get_market_pe(benchmark: str = "SPY") -> float:
    try:
        info = yf.Ticker(benchmark).info or {}
        return float(info.get("forwardPE") or info.get("trailingPE") or 22.0)
    except Exception:
        return 22.0


def fetch_stock_data(symbol: str) -> dict:
    ticker = yf.Ticker(symbol)
    info = ticker.info or {}
    hist_3y = ticker.history(period="3y")

    if hist_3y.empty:
        raise ValueError(f"Немає історії цін для {symbol}")

    closes = hist_3y["Close"].dropna().tolist()
    price_now = float(closes[-1])
    price_1w = float(closes[-6]) if len(closes) >= 6 else float(closes[0])
    price_1m = float(closes[-22]) if len(closes) >= 22 else float(closes[0])

    inc = ticker.income_stmt
    bal = ticker.balance_sheet
    cf = ticker.cashflow

    revenues = _get_series(inc, ["Total Revenue", "Operating Revenue"])
    net_incomes = _get_series(inc, ["Net Income", "Net Income Common Stockholders"])
    op_incomes = _get_series(inc, ["Operating Income", "EBIT"])
    shares = _get_series(inc, ["Basic Average Shares", "Diluted Average Shares"])
    fcfs = _get_series(cf, ["Free Cash Flow"])
    sbcs = _get_series(cf, ["Stock Based Compensation"])
    total_debt_s = _get_series(bal, ["Total Debt"])
    cash_s = _get_series(bal, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"])
    equity_s = _get_series(bal, ["Stockholders Equity", "Total Equity Gross Minority Interest"])

    # Приблизний медіанний історичний P/E за 3 роки на основі поквартальних цін і поточного EPS
    trailing_eps = info.get("trailingEps")
    trailing_pe = info.get("trailingPE")
    forward_pe = info.get("forwardPE")
    hist_pe_median = trailing_pe
    if trailing_eps and trailing_eps > 0 and len(closes) > 60:
        sampled_prices = closes[::21]  # раз на ~місяць
        pe_series = [p / trailing_eps for p in sampled_prices if p > 0]
        if pe_series:
            hist_pe_median = round(statistics.median(pe_series), 2)

    eps_growth = info.get("earningsGrowth") or info.get("revenueGrowth") or 0.12
    peg = info.get("trailingPegRatio") or info.get("pegRatio")
    if not peg and forward_pe and eps_growth > 0:
        peg = round(forward_pe / (eps_growth * 100), 2)

    # Останні 3 заголовки новин
    raw_news = getattr(ticker, "news", None) or []
    headlines = []
    for item in raw_news[:3]:
        content = item.get("content") if isinstance(item.get("content"), dict) else item
        title = content.get("title")
        if title:
            headlines.append(title)

    return {
        "ticker": symbol,
        "name": info.get("shortName", symbol),
        "sector": info.get("sector", "N/A"),
        "price": round(price_now, 2),
        "change_1w_pct": round((price_now - price_1w) / price_1w * 100, 2),
        "change_1m_pct": round((price_now - price_1m) / price_1m * 100, 2),
        "forward_pe": round(forward_pe, 2) if forward_pe else None,
        "trailing_pe": round(trailing_pe, 2) if trailing_pe else None,
        "hist_pe_median": hist_pe_median,
        "trailing_eps": trailing_eps,
        "forward_eps": info.get("forwardEps"),
        "peg": round(peg, 2) if peg else None,
        "rev_growth": info.get("revenueGrowth") or 0.0,
        "eps_growth": float(eps_growth),
        "gross_margin": info.get("grossMargins") or 0.0,
        "op_margin": info.get("operatingMargins") or 0.0,
        "roe": info.get("returnOnEquity") or 0.0,
        "fcf": fcfs[0] if fcfs else (info.get("freeCashflow") or 0.0),
        "sbc": sbcs[0] if sbcs else 0.0,
        "market_cap": info.get("marketCap") or 1,
        "total_debt": total_debt_s[0] if total_debt_s else (info.get("totalDebt") or 0.0),
        "total_cash": cash_s[0] if cash_s else (info.get("totalCash") or 0.0),
        "ebitda": info.get("ebitda") or 1,
        "revenues_hist": revenues,
        "net_incomes_hist": net_incomes,
        "op_incomes_hist": op_incomes,
        "shares_hist": shares,
        "equity_hist": equity_s,
        "headlines": headlines,
    }
