import math
import statistics


def score_company(raw: dict, market_pe: float, moat_score: int = 8) -> dict:
    # =========================================================================
    # БЛОК 1: ЯКІСТЬ БІЗНЕСУ (8 критеріїв, сума 100 балів) + RED FLAGS
    # =========================================================================
    rev_g = raw["rev_growth"]
    eps_g = raw["eps_growth"]

    # 1. Ріст (макс. 20)
    growth_pts = 20 if (rev_g >= 0.20 and eps_g >= 0.20) else (
        15 if rev_g >= 0.12 else (9 if rev_g > 0.03 else 2)
    )

    # 2. Прибутковість — серія прибуткових років (макс. 15)
    nis = raw["net_incomes_hist"]
    prof_years = sum(1 for x in nis if x > 0)
    prof_pts = 15 if (len(nis) >= 3 and prof_years == len(nis)) else (
        10 if prof_years >= 2 else (5 if prof_years >= 1 else 0)
    )

    # 3. Прогнозованість — стабільність темпів росту виручки (макс. 15)
    revs = raw["revenues_hist"]
    pred_pts = 8
    if len(revs) >= 3:
        yoy = [(revs[i] - revs[i + 1]) / abs(revs[i + 1]) for i in range(len(revs) - 1) if revs[i + 1] != 0]
        if yoy:
            stdev = statistics.pstdev(yoy) if len(yoy) > 1 else 0.05
            all_positive = all(g > 0 for g in yoy)
            if all_positive and stdev < 0.15:
                pred_pts = 15
            elif all_positive:
                pred_pts = 11
            else:
                pred_pts = 5

    # 4. Моат — конкурентний захист (макс. 15, береться з watchlist.json)
    moat_pts = max(0, min(15, int(moat_score)))

    # 5. Маржа (макс. 10)
    gm, om = raw["gross_margin"], raw["op_margin"]
    margin_pts = 10 if (gm >= 0.55 and om >= 0.25) else (
        7 if (gm >= 0.35 and om >= 0.12) else (4 if om > 0 else 0)
    )

    # 6. Баланс — Net Debt / EBITDA (макс. 10)
    net_debt = raw["total_debt"] - raw["total_cash"]
    nd_ebitda = net_debt / raw["ebitda"] if raw["ebitda"] > 0 else 5.0
    balance_pts = 10 if net_debt <= 0 else (7 if nd_ebitda < 1.5 else (4 if nd_ebitda < 3.0 else 0))

    # 7. Капітал (ROIC) і SBC (макс. 10)
    fcf = raw["fcf"]
    sbc = raw["sbc"]
    sbc_ratio = (sbc / fcf) if fcf > 0 else 1.0
    roic_est = raw["roe"]
    cap_pts = 10 if (roic_est >= 0.20 and sbc_ratio < 0.15) else (
        6 if (roic_est >= 0.12 and sbc_ratio < 0.30) else 2
    )

    # 8. Дисципліна — відсутність розмиття акцій (макс. 5)
    shares = raw["shares_hist"]
    disp_pts = 3
    if len(shares) >= 2 and shares[-1] > 0:
        dilution = (shares[0] - shares[-1]) / shares[-1]
        disp_pts = 5 if dilution <= 0.01 else (3 if dilution <= 0.05 else 0)

    raw_quality = growth_pts + prof_pts + pred_pts + moat_pts + margin_pts + balance_pts + cap_pts + disp_pts

    # Red Flags (штрафи)
    red_flags = []
    penalty = 0
    if fcf <= 0:
        red_flags.append("Від'ємний вільний грошовий потік (FCF <= 0)")
        penalty += 8
    elif sbc_ratio > 0.35:
        red_flags.append(f"Високий SBC: виплати акціями з'їдають {round(sbc_ratio * 100)}% FCF")
        penalty += 4
    if nd_ebitda > 3.0:
        red_flags.append(f"Високе боргове навантаження (Net Debt/EBITDA = {round(nd_ebitda, 1)}x)")
        penalty += 4
    if len(shares) >= 2 and shares[-1] > 0 and ((shares[0] - shares[-1]) / shares[-1]) > 0.08:
        red_flags.append("Суттєве розмиття частки акціонерів (>8% за період)")
        penalty += 4

    quality_score = max(0, raw_quality - penalty)
    if fcf <= 0 and prof_years == 0:
        grade = "E"
    elif quality_score >= 80 and moat_pts >= 11:
        grade = "A"
    elif quality_score >= 70:
        grade = "B"
    elif quality_score >= 55:
        grade = "C"
    else:
        grade = "D"

    # =========================================================================
    # БЛОК 2: 5 ЛІНЗ ОЦІНКИ ЦІНИ (від -2 до +2 кожна, сума від -10 до +10)
    # =========================================================================
    f_pe = raw["forward_pe"]
    t_pe = raw["trailing_pe"]
    hist_pe = raw["hist_pe_median"]
    peg = raw["peg"]
    adj_fcf = fcf - sbc
    adj_fcf_yield = (adj_fcf / raw["market_cap"]) * 100
    sp500_eps_growth = 0.10  # базовий орієнтир росту S&P 500 (~10%)

    # Лінза 1: Проти ринку (S&P 500)
    l1 = 0
    if f_pe:
        ratio = f_pe / market_pe
        l1 = 2 if ratio < 0.8 else (1 if ratio <= 1.05 else (-1 if ratio <= 1.4 else -2))

    # Лінза 2: Проти власної історії (3Y медіанний P/E)
    l2 = 0
    cur_pe = f_pe or t_pe
    if cur_pe and hist_pe and hist_pe > 0:
        h_ratio = cur_pe / hist_pe
        l2 = 2 if h_ratio < 0.8 else (1 if h_ratio <= 1.0 else (-1 if h_ratio <= 1.25 else -2))

    # Лінза 3: PEG (ціна за ріст)
    l3 = 0
    if peg:
        l3 = 2 if peg < 0.9 else (1 if peg <= 1.3 else (-1 if peg <= 2.0 else -2))

    # Лінза 4: Реальна дохідність FCF після SBC
    l4 = 2 if adj_fcf_yield >= 5.0 else (1 if adj_fcf_yield >= 3.0 else (-1 if adj_fcf_yield >= 1.0 else -2))

    # Лінза 5: Ріст EPS проти ринку
    l5 = 2 if eps_g >= sp500_eps_growth * 2 else (1 if eps_g >= sp500_eps_growth * 1.2 else (-1 if eps_g < 0.05 else 0))

    lenses_total = l1 + l2 + l3 + l4 + l5

    if lenses_total >= 4:
        price_word = "Дешево" if grade in ("A", "B", "C") else "Пастка дешевизни"
    elif lenses_total >= 1:
        price_word = "Справедлива"
    else:
        price_word = "Дорого, але росте" if rev_g >= 0.15 else "Дорого без росту"

    # =========================================================================
    # БЛОК 3: АРИФМЕТИКА Х2 (3 СЦЕНАРІЇ НА 5 РОКІВ) + ВЕРДИКТ + ЦІНА ВХОДУ
    # =========================================================================
    base_pe = cur_pe or 25.0
    base_g = min(max(eps_g, 0.06), 0.28)

    def calc_scenario(g_rate: float, exit_pe: float) -> dict:
        cagr = ((1 + g_rate) * ((exit_pe / base_pe) ** (1 / 5)) - 1)
        years_2x = round(math.log(2) / math.log(1 + cagr), 1) if cagr > 0.01 else None
        return {
            "cagr_pct": round(cagr * 100, 1),
            "years_to_2x": years_2x,
            "exit_pe": round(exit_pe, 1),
        }

    scenarios = {
        "bear": calc_scenario(base_g * 0.65, min(base_pe * 0.75, 20.0)),
        "base": calc_scenario(base_g * 0.85, min(base_pe * 0.90, 26.0)),
        "bull": calc_scenario(base_g * 1.05, min(base_pe, 32.0)),
    }

    base_cagr = scenarios["base"]["cagr_pct"]

    # Фінальний вердикт за правилами Матриці
    if grade in ("A", "B") and lenses_total >= 4 and base_cagr >= 15:
        verdict = "STRONG BUY"
    elif grade in ("A", "B") and lenses_total >= 1 and base_cagr >= 12:
        verdict = "BUY"
    elif grade in ("A", "B"):
        verdict = "BUY WAIT"
    elif grade == "C" and lenses_total >= 4 and base_cagr >= 15:
        verdict = "BUY"
    else:
        verdict = "AVOID"

    # Цільова ціна входу для BUY WAIT (ціна, за якої базовий CAGR стає >= 15% річних)
    target_buy_price = None
    if verdict == "BUY WAIT":
        projected_5y_price = raw["price"] * ((1 + base_cagr / 100) ** 5)
        target_buy_price = round(projected_5y_price / (1.15 ** 5), 2)

    return {
        "ticker": raw["ticker"],
        "name": raw["name"],
        "sector": raw["sector"],
        "price": raw["price"],
        "target_buy_price": target_buy_price,
        "change_1w_pct": raw["change_1w_pct"],
        "change_1m_pct": raw["change_1m_pct"],
        "verdict": verdict,
        "quality": {
            "score": quality_score,
            "grade": grade,
            "breakdown": {
                "Ріст (20)": growth_pts,
                "Прибутковість (15)": prof_pts,
                "Прогнозованість (15)": pred_pts,
                "Моат (15)": moat_pts,
                "Маржа (10)": margin_pts,
                "Баланс (10)": balance_pts,
                "Капітал/SBC (10)": cap_pts,
                "Дисципліна (5)": disp_pts,
            },
            "red_flags": red_flags,
        },
        "valuation": {
            "price_word": price_word,
            "lenses_total": lenses_total,
            "forward_pe": f_pe,
            "hist_pe_median": hist_pe,
            "peg": peg,
            "adj_fcf_yield_pct": round(adj_fcf_yield, 2),
            "lenses": {
                "Проти S&P 500": l1,
                "Проти історії": l2,
                "PEG (ціна росту)": l3,
                "FCF Yield (після SBC)": l4,
                "Ріст проти ринку": l5,
            },
        },
        "scenarios": scenarios,
        "headlines": raw["headlines"],
    }
