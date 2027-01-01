import math
from constants import BASKET_RULES, CYCLE_SENSITIVE_BASKETS, MATRIX_TABLE, VALID_SUBSECTORS
from scoring_utils import (
    build_decay_rates,
    build_why_verdict,
    calc_5y_cagr_schedule,
    calc_quality_breakdown,
    evaluate_lenses,
    grade_rank,
    verdict_rank,
)

def score_company(raw: dict, market_pe: float, profile: dict | None = None) -> dict:
    profile = profile or {}
    critical_flags = list(profile.get("manual_critical_flags") or ())
    serious_flags = list(profile.get("manual_serious_flags") or ())
    penalty = 8.0 * len(critical_flags) + 4.0 * len(serious_flags)

    # Єдиний геометричний крок росту EPS за 2 роки
    rev_g = raw.get("rev_growth")
    eps_g_y1 = raw.get("eps_growth")
    eps_g_y2 = raw.get("eps_growth_y2")
    if eps_g_y1 is not None and eps_g_y2 is not None and (1.0 + eps_g_y1) > 0 and (1.0 + eps_g_y2) > 0:
        if eps_g_y1 < -0.15 and eps_g_y2 >= 0.15:
            eps_g = eps_g_y2
        else:
            eps_g = math.sqrt((1.0 + eps_g_y1) * (1.0 + eps_g_y2)) - 1.0
    else:
        eps_g = eps_g_y1 if eps_g_y1 is not None else eps_g_y2

    # gate 1: quality and flags
    q_data = calc_quality_breakdown(raw, profile, eps_g)
    known_risks = q_data["risks"]
    missing_fields = q_data["missing"]

    fcf = raw.get("fcf")
    sbc = raw.get("sbc")
    ocf = raw.get("ocf")
    capex = raw.get("capex")
    ext_fin = raw.get("external_financing") or 0.0
    capex_covered = bool(ocf is not None and capex is not None and ocf >= capex)
    capex_in_debt = False
    ext_capex_cap_b = False

    q_fcf = raw.get("quarterly_fcf") or list()
    neg_q_streak = 0
    for q_val in q_fcf:
        if q_val < 0:
            neg_q_streak += 1
        else:
            break

    is_financial = raw.get("sector") == "Financial Services"
    if not is_financial:
        if fcf is not None and fcf < 0 and not capex_covered:
            critical_flags.append("Вільний грошовий потік від'ємний і capex перевищує OCF (-8)")
            penalty += 8.0
        elif neg_q_streak >= 4:
            critical_flags.append(f"Вільний грошовий потік від'ємний {neg_q_streak} квартали поспіль (-8)")
            penalty += 8.0
        elif neg_q_streak >= 2 and fcf is not None and fcf > 0:
            known_risks.append(f"Сезонність: FCF від'ємний {neg_q_streak} кв. поспіль при додатному річному FCF")

    e_beats = raw.get("earnings_beats")
    e_total = raw.get("earnings_total") or 0
    if e_total >= 4 and e_beats is not None and e_beats <= 1:
        serious_flags.append(f"Прибуток рідко кращий за прогноз аналітиків ({e_beats} з {e_total} кв.) (-4)")
        penalty += 4.0

    if profile.get("lowered_guidance"):
        critical_flags.append("Компанія знизила свій прогноз (-8)")
        penalty += 8.0

    cc = profile.get("client_concentration") or {}
    top1, top2 = cc.get("top1_pct"), cc.get("top2_pct")
    if top1 is not None and top1 >= 40:
        critical_flags.append(f"Критична концентрація: один клієнт дає {top1}% виручки (-8)")
        penalty += 8.0
    elif (top1 is not None and top1 >= 25) or (top2 is not None and top2 >= 33):
        serious_flags.append("Висока концентрація виручки у 1–2 клієнтах (-4)")
        penalty += 4.0

    net_debt = q_data["net_debt"]
    nd_ebitda = q_data["nd_ebitda"]
    if capex and ocf and capex > 0.5 * ocf and ext_fin > 0.25 * capex:
        known_risks.append("Зовнішнє фінансування capex > 25% у capex-важкої компанії")
        if net_debt is not None and (net_debt > 0 or (nd_ebitda is not None and nd_ebitda > 1.5)):
            ext_capex_cap_b = True
            capex_in_debt = True

    quality_score = round(max(0.0, q_data["raw_score"] - penalty), 1)
    scale_grade = "A" if quality_score >= 80.0 else ("B" if quality_score >= 70.0 else ("C" if quality_score >= 55.0 else "D"))

    # Рівень E та стелі
    ceilings = list()
    revs = raw.get("revenues_hist") or list()
    latest_rev = revs[0] if revs else 0.0
    reviewed = bool(profile.get("reviewed", False))
    moat_by_ai = bool(profile.get("moat_by_ai", False))

    is_sbc_eating_cf = (
        (
            fcf is not None and fcf > 0 and sbc is not None and sbc >= fcf
            and (not capex_covered or (latest_rev > 0 and (sbc / latest_rev) > 0.20))
        )
        or ((fcf is None or fcf <= 0) and sbc is not None and latest_rev > 0 and (sbc / latest_rev) > 0.20)
    )

    if q_data["prof_streak"] == 0 and q_data["has_nis"]:
        grade = "E"
        ceilings.append("Рівень E: компанія збиткова")
    elif is_sbc_eating_cf:
        grade = "E"
        ceilings.append("Рівень E: SBC з'їдає грошовий потік")
    elif profile.get("unclear_business"):
        grade = "E"
        ceilings.append("Рівень E: бізнес незрозумілий")
    else:
        grade = scale_grade

    def apply_cap(max_g: str, reason: str):
        nonlocal grade
        if grade_rank(grade) > grade_rank(max_g):
            grade = max_g
            ceilings.append(f"Стеля {max_g}: {reason}")

    if q_data["unclassified"]:
        apply_cap("C", "немає класифікації (ні типу бізнесу, ні моату)")
        
    has_sbc_kill_line = any("SBC > 30%" in f for f in serious_flags) or bool(profile.get("kill_line_wait"))
    if has_sbc_kill_line and num_verdict == "BUY":
        num_verdict = "BUY WAIT"
        verdict_note = "перейдено ліміт SBC > 30% від FCF, тому BUY WAIT"
        
    if not reviewed or moat_by_ai:
        apply_cap("B", "не переглянута вручну або моат від ШІ")
    if q_data["has_nis"]:
        if q_data["prof_streak"] < 2:
            apply_cap("C", "прибуткова менше 2 років")
        elif q_data["prof_streak"] < 4:
            apply_cap("B", "прибуткова менше 4 років")
    if q_data["moat_name"] not in ("монополія", "олігополія", "мережевий ефект"):
        apply_cap("B", "рівень A вимагає монополію, олігополію або мережевий ефект")
    if critical_flags:
        apply_cap("C", "наявний критичний прапорець якості")
    if nd_ebitda is not None:
        if nd_ebitda > 5.0 and ((fcf is not None and fcf <= 0) or capex_in_debt):
            apply_cap("D", "борг > 5x EBITDA при від'ємному FCF або capex у борг")
        elif nd_ebitda > 3.0 and capex_in_debt:
            apply_cap("C", "борг > 3x EBITDA з capex не зі своїх грошей")
    if ext_capex_cap_b:
        apply_cap("B", "зовнішнє фінансування capex лягає на баланс")
    if profile.get("lowered_guidance"):
        apply_cap("B", "знижений guidance")
    if rev_g is not None and eps_g is not None and (rev_g < 0.10 or eps_g < 0.14):
        apply_cap("B", "ріст нижче планки для A (виручка >= 10%, EPS >= 14%)")
    if profile.get("manual_level_cap"):
        apply_cap(profile["manual_level_cap"], profile.get("manual_cap_reason", "рівень обмежено через ризик, позначений вручну"))

    completeness_pct = round(max(0.0, (10 - len(set(missing_fields))) / 10.0 * 100))
    
    # gate 2: Базис оцінки, Арифметика x2 та 5 лінз
    mcap = raw.get("market_cap") or 1
    f_pe, t_pe = raw.get("forward_pe"), raw.get("trailing_pe")
    basket = profile.get("basket", "споживчий бренд")

    mult = f_pe or t_pe
    basis = "NTM P/E" if f_pe else ("P/E" if t_pe else None)
    basis_note = ""

    if not mult or mult <= 0:
        if fcf and fcf > 0:
            mult, basis, basis_note = round(mcap / fcf, 2), "P/FCF", "Обрано P/FCF"
        elif ocf and ocf > 0 and not ((fcf is not None and fcf < 0) and not capex_covered):
            mult, basis, basis_note = round(mcap / ocf, 2), "P/OCF", "Обрано P/OCF"
        else:
            mult, basis = None, None

    peg = round(mult / (eps_g * 100), 2) if (mult and eps_g and eps_g > 0) else raw.get("peg")

    ttm_g = raw.get("ttm_eps_growth")
    is_cycle_peak = False
    cycle_warning = None
    if basket in CYCLE_SENSITIVE_BASKETS and ttm_g is not None:
        if ttm_g >= 9.0:
            cycle_warning = "Вихід зі збитку в прибуток за 12 міс."
            known_risks.append(cycle_warning)
        elif ttm_g > 1.0:
            is_cycle_peak = True
            cycle_warning = f"Можливий пік циклу: ріст EPS за 12 міс. +{round(ttm_g * 100)}%"
            known_risks.append(cycle_warning)

    pe_avg = raw.get("pe_avg") or mult or 25.0
    pe_min = raw.get("pe_5y_min")
    cur_mult_safe = mult or 25.0

    s1 = raw.get("eps_step_1") if raw.get("eps_step_1") is not None else (eps_g_y2 if eps_g_y2 is not None else (eps_g or 0.10))
    post_ntm_step = (eps_g_y2 * 0.5) if eps_g_y2 is not None else ((eps_g * 0.5) if eps_g is not None else 0.10)
    
    
    is_predictable = q_data["breakdown"]["Прогнозованість (15)"] >= 14.0
    decay_rate = 0.95 if is_predictable else 0.90
    decay_floor = 0.05 if is_predictable else 0.04

    # Якщо крок 2-го року спотворений разовою статтею (більш ніж удвічі нижчий за середній 2-річний ріст),
    # беремо стабільний середній геометричний крок eps_g
    # Якщо компанія у фазі інвестицій (немає NTM P/E або ріст EPS спотворений переходом у збиток < -50%),
    # для 5-річного сценарію використовуємо прогноз росту виручки
    if (basis != "NTM P/E" or eps_g is None or eps_g <= -0.50) and rev_g is not None and rev_g > 0:
        start_step = rev_g
    elif eps_g_y2 is not None and eps_g is not None and eps_g_y2 >= eps_g * 0.6:
        start_step = eps_g_y2
    else:
        start_step = eps_g if eps_g is not None else 0.10

    base_rates = build_decay_rates(start_step, decay=decay_rate, floor=decay_floor)

    base_exit_pe = min(cur_mult_safe, pe_avg, 45.0)
    if basis not in ("NTM P/E", "P/E"):
        bull_exit_pe = round(base_exit_pe * 1.20, 2)
    elif cur_mult_safe >= 45.0:
        bull_exit_pe = min(cur_mult_safe, 50.0)
    elif basket in CYCLE_SENSITIVE_BASKETS:
        bull_exit_pe = min(32.0, round(cur_mult_safe * 1.10, 2))
    else:
        if pe_avg > cur_mult_safe:
            target_bull = min(pe_avg, cur_mult_safe * 1.15)
        else:
            target_bull = cur_mult_safe * 1.05
        bull_exit_pe = min(35.0, round(target_bull, 2))
        
    if pe_min and pe_min > 0:
        scaled_min = pe_min * (cur_mult_safe / t_pe) if (basis == "NTM P/E" and t_pe and t_pe > 0) else pe_min
        bear_exit_pe = min(cur_mult_safe * 0.85, max(16.0, scaled_min))
    else:
        bear_exit_pe = min(cur_mult_safe * 0.55, 16.0)
    bear_exit_pe = min(bear_exit_pe, base_exit_pe * 0.90)

    bear_rates = list((0.0, 0.0, 0.0, 0.0, 0.0)) if is_cycle_peak else [r * 0.45 for r in base_rates]
    base_scen = calc_5y_cagr_schedule(raw["price"], cur_mult_safe, base_exit_pe, base_rates)
    bear_scen = calc_5y_cagr_schedule(raw["price"], cur_mult_safe, bear_exit_pe, bear_rates)
    bull_scen = calc_5y_cagr_schedule(raw["price"], cur_mult_safe, bull_exit_pe, base_rates)
    base_cagr = base_scen["cagr_pct"]

    adj_fcf_yield = (((fcf or 0.0) - (sbc or 0.0)) / mcap) * 100
    price_word, lenses, lenses_total, price_flags = evaluate_lenses(
        raw, market_pe, grade, quality_score, mult, basis, peg, eps_g, base_cagr, adj_fcf_yield, capex_covered, is_cycle_peak
    )

    # after matrix
    broken_thesis = bool(profile.get("lowered_guidance") or profile.get("broken_thesis"))
    buy_cagr_bar = 14.0 if grade == "A" else 15.0
    verdict_note = None
    num_verdict = "БРАКУЄ ДАНИХ"

    if not mult or not basis or (eps_g is None and (rev_g is None or rev_g <= 0)):
        num_verdict = "БРАКУЄ ДАНИХ"
    elif grade == "E":
        num_verdict = "AVOID"
    elif broken_thesis:
        num_verdict = "BUY WAIT" if grade in ("A", "B", "C") else "AVOID"
    elif grade == "A" and peg is not None and 0 < peg < 0.5:
        num_verdict = "BUY"
    else:
        num_verdict = MATRIX_TABLE.get((grade, price_word), "AVOID")

    if num_verdict == "BUY" and grade in ("A", "B") and price_word == "Дешево":
        if (
            rev_g is not None and rev_g >= 0.10
            and eps_g is not None and eps_g >= 0.14
            and reviewed and not moat_by_ai
            and completeness_pct >= 60
            and not critical_flags
            and base_cagr >= buy_cagr_bar
        ):
            if bear_scen["cagr_pct"] >= 0.0:
                num_verdict = "STRONG BUY"
            else:
                verdict_note = f"песимістичний сценарій дає {bear_scen['cagr_pct']}% на рік, тому BUY, а не STRONG BUY"

    if num_verdict in ("STRONG BUY", "BUY"):
        if critical_flags:
            num_verdict = "BUY WAIT" if grade in ("A", "B", "C") else "AVOID"
        elif base_cagr < 10.0:
            num_verdict = "BUY WAIT"
            verdict_note = f"базовий CAGR {base_cagr}% нижче 10%, тому BUY WAIT"
        elif num_verdict == "STRONG BUY" and base_cagr < buy_cagr_bar:
            num_verdict = "BUY"
            verdict_note = f"базовий CAGR {base_cagr}% нижче планки {buy_cagr_bar}%, тому BUY"

    has_sbc_kill_line = any("SBC > 30%" in f for f in serious_flags) or bool(profile.get("kill_line_wait"))
    if has_sbc_kill_line and num_verdict == "BUY":
        num_verdict = "BUY WAIT"
        verdict_note = "перейдено ліміт SBC > 30% від FCF, тому BUY WAIT"

    if (not reviewed or moat_by_ai) and verdict_rank(num_verdict) > verdict_rank("BUY"):
        num_verdict = "BUY"
    if q_data["unclassified"] and verdict_rank(num_verdict) > verdict_rank("BUY WAIT"):
        num_verdict = "BUY WAIT"

    rule = BASKET_RULES.get(basket, "pass")
    final_verdict = num_verdict
    gate0_note = None

    if profile.get("unclear_business"):
        final_verdict = "AVOID"
    elif rule == "stop" and not profile.get("manual_exception"):
        auto_exc = (q_data["eff_margin"] is not None and q_data["eff_margin"] >= 0.25 and q_data["moat_pts"] >= 12.0)
        if not auto_exc:
            final_verdict = "НЕ МІЙ СЕКТОР"
            gate0_note = f"За цифрами: {num_verdict}"
    elif rule == "speculation":
        if num_verdict == "AVOID":
            final_verdict = "AVOID"
        elif num_verdict != "БРАКУЄ ДАНИХ":
            final_verdict = "СПЕКУЛЯЦІЯ"

    if final_verdict == "НЕ МІЙ СЕКТОР":
        verdict_note = None

    if final_verdict in ("AVOID", "НЕ МІЙ СЕКТОР") or grade == "E":
        pos_advice = "0%"
    elif q_data["unclassified"] or final_verdict == "СПЕКУЛЯЦІЯ" or grade == "D":
        pos_advice = "0% – 1% (трекінгова)"
    elif grade == "C":
        pos_advice = "1% – 5%"
    elif grade == "A" and final_verdict == "STRONG BUY":
        pos_advice = "5% – 15%"    
    else:
        pos_advice = "5% – 10%"

    target_buy_price = None
    if (final_verdict == "BUY WAIT" or (final_verdict == "НЕ МІЙ СЕКТОР" and num_verdict == "BUY WAIT")) and (not mult or mult < 60.0):
        proj_5y = raw["price"] * ((1.0 + base_cagr / 100.0) ** 5)
        cagr_entry = proj_5y / ((1.0 + buy_cagr_bar / 100.0) ** 5)
        fair_entry_pe = min(22.0, max(18.5, (eps_g or 0.12) * 100.0 * 0.75))
        if mult and mult > fair_entry_pe and cagr_entry >= raw["price"]:
            target_buy_price = round(raw["price"] * (fair_entry_pe / mult), 2)
        else:
            target_buy_price = round(min(cagr_entry, raw["price"] * 0.95), 2)

    raw_y1 = eps_g_y1 if eps_g_y1 is not None else 0.0
    valid_subsectors = [s for s in (profile.get("subsectors") or ()) if s in VALID_SUBSECTORS]

    why_verdict = build_why_verdict(
        final_verdict, grade, quality_score, price_word, rev_g, eps_g,
        base_cagr, bear_scen["cagr_pct"], critical_flags + serious_flags,
        ceilings, cycle_warning, known_risks, target_buy_price, pos_advice, gate0_note,
    )

    return {
        "ticker": raw["ticker"],
        "name": raw["name"],
        "sector": raw["sector"],
        "basket": basket,
        "indexes": profile.get("indexes") or list(),
        "subsectors": valid_subsectors,
        "price": raw["price"],
        "target_buy_price": target_buy_price,
        "change_1w_pct": raw["change_1w_pct"],
        "change_1m_pct": raw["change_1m_pct"],
        "verdict": final_verdict,
        "numbers_verdict": num_verdict,
        "verdict_note": verdict_note,
        "why_verdict": why_verdict,
        "gate0_note": gate0_note,
        "position_advice": pos_advice,
        "completeness_pct": completeness_pct,
        "ntm_pe_days": raw.get("ntm_pe_days") or 0,
        "insider_summary": raw.get("insider_summary") or {"buys": 0, "sales": 0},
        "quality": {
            "score": quality_score,
            "scale_grade": scale_grade,
            "grade": grade,
            "ceilings": ceilings,
            "missing_fields": sorted(set(missing_fields)),
            "breakdown": q_data["breakdown"],
            "red_flags": critical_flags + serious_flags,
            "known_risks": known_risks,
        },
        "valuation": {
            "basis": basis,
            "basis_note": basis_note,
            "multiplier": mult,
            "price_word": price_word,
            "lenses_total": lenses_total,
            "eps_growth_2y_pct": round(eps_g * 100, 1) if eps_g is not None else None,
            "peg": peg,
            "adj_fcf_yield_pct": round(adj_fcf_yield, 2),
            "lenses": lenses,
            "price_flags": price_flags,
            "cycle_warning": cycle_warning,
        },
        "scenarios": {
            "bear": bear_scen,
            "base": base_scen,
            "bull": bull_scen,
            "y1_capped_100": raw_y1 > 1.0,
            "raw_y1_pct": round(raw_y1 * 100, 1),
        },
        "headlines": raw.get("headlines") or list(),
    }

