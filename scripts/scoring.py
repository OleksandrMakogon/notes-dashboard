from math import isfinite


def _score_range(value, low, high):
    if value is None:
        return 50
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 50
    if not isfinite(number):
        return 50
    if low == high:
        return 100 if number >= high else 0
    score = (number - low) / (high - low) * 100
    return max(0, min(100, round(score)))


def _five_year_cagr_score(cagr):
    if cagr is None:
        return 50
    return _score_range(cagr * 100, 0, 25)


def score_stock(stock: dict) -> dict:
    lenses = {
        "growth": round(
            (
                _score_range(stock.get("revenue_growth"), 0, 0.25)
                + _score_range(stock.get("earnings_growth"), 0, 0.25)
                + _five_year_cagr_score(stock.get("five_year_cagr"))
            )
            / 3
        ),
        "profitability": round(
            (
                _score_range(stock.get("profit_margins"), 0.05, 0.30)
                + _score_range(stock.get("operating_margins"), 0.05, 0.30)
                + _score_range(stock.get("return_on_equity"), 0.10, 0.30)
            )
            / 3
        ),
        "valuation": round(
            (
                _score_range(
                    -float(stock["pe_ratio"])
                    if stock.get("pe_ratio") is not None
                    else None,
                    -40,
                    -10,
                )
                + _score_range(
                    -float(stock["forward_pe"])
                    if stock.get("forward_pe") is not None
                    else None,
                    -40,
                    -10,
                )
                + _score_range(
                    -float(stock["peg_ratio"])
                    if stock.get("peg_ratio") is not None
                    else None,
                    -3,
                    -0.5,
                )
            )
            / 3
        ),
        "balance_sheet": round(
            (
                _score_range(
                    -float(stock["debt_to_equity"])
                    if stock.get("debt_to_equity") is not None
                    else None,
                    -150,
                    -20,
                )
                + _score_range(stock.get("free_cash_flow"), 0, 10_000_000_000)
            )
            / 2
        ),
        "risk": round(
            (
                100 - _score_range(abs(stock["beta"] or 1), 0.5, 2)
                if stock.get("beta") is not None
                else 50
            )
        ),
    }

    quality_score = round(
        lenses["growth"] * 0.25
        + lenses["profitability"] * 0.25
        + lenses["valuation"] * 0.20
        + lenses["balance_sheet"] * 0.20
        + lenses["risk"] * 0.10
    )

    if quality_score >= 75:
        verdict = "Strong"
    elif quality_score >= 55:
        verdict = "Watch"
    else:
        verdict = "Weak"

    result = dict(stock)
    result["lenses"] = lenses
    result["quality_score"] = quality_score
    result["verdict"] = verdict
    if result.get("five_year_cagr") is not None:
        result["five_year_cagr"] = round(result["five_year_cagr"] * 100, 2)
    return result
