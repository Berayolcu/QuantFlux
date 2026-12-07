"""
QuantFlux What-If Stres Testi ve Duyarlılık Simülasyon Motoru (v3.3)
Bilanço Şok Yansıtma Modeli (Muhasebe Tutarlı & Piyasa Volatilitesi Temelli):
- Girdi Parametreleri:
  1. Satış Maliyeti Artışı (% cogs_increase_pct)
  2. Kur Şoku (USD/TRY % fx_shock_pct)
  3. Politika Faizi Değişimi (bps interest_rate_hike_bps)
  4. Talep / Ciro Daralması (% demand_contraction_pct)
- Bilanço İletim Mekanizması:
  1. Talep şoku -> Satış hasılatında daralma + değişken satış maliyetlerinde (COGS) hacimle orantılı düşüş
  2. Maliyet şoku + kur şoku ithal girdi payı -> Hacim-düzeltilmiş satış maliyetinde birim maliyet enflasyonu
  3. Brüt Kâr değişimi -> FAVÖK (EBITDA) değişimine 1:1 muhasebe tutarlılığıyla yansır
  4. Politika faizi artışı -> Değişken faizli kısa vadeli borç üzerinden finansman gideri artışı
  5. Şirketin yabancı para net pozisyonu -> Kambiyo kâr/zararı
  6. Vergi Öncesi Kâr (EBT) değişimine %25 Kurumlar Vergisi kalkanı/etkisi uygulanarak Net Kâr elde edilir
  7. Stres Altında %99 VaR / CVaR -> Kâr yerine Piyasa Değeri × Tarihsel Volatilite × Stres Çarpanı ile hesaplanır
"""

from typing import Dict, List, Any, Optional, Tuple
import math

from sqlalchemy.orm import Session

CORPORATE_TAX_RATE = 0.25
DEFAULT_DAILY_VOLATILITY = 0.022  # ~35% yıllık BIST hisse volatilitesi fallback'i
Z_SCORE_99 = 2.3263478740408408   # Normal dağılım %99 tek kuyruk kantili


def _pick_float(d: Dict[str, Any], *keys: str, default: float = 0.0) -> float:
    """Explicitly preserve legitimate 0.0 values; only fall back when key is missing or None."""
    for k in keys:
        if k in d and d[k] is not None:
            try:
                return float(d[k])
            except (TypeError, ValueError):
                continue
    return default


def _safe_pct_change(stressed: float, base: float) -> float:
    if base == 0:
        return 0.0
    return round(((stressed - base) / abs(base)) * 100.0, 1)


def _estimate_historical_daily_vol(
    ticker_clean: str,
    db: Optional[Session] = None,
    lookback_bars: int = 252,
) -> Tuple[float, str]:
    """
    Computes historical daily log-return volatility from SQLite `price_bars`.
    Falls back to `DEFAULT_DAILY_VOLATILITY` when fewer than 20 bars exist.
    """
    try:
        from backend.database import SessionLocal
        from backend.models import PriceBar

        own_session = db is None
        session = db if db is not None else SessionLocal()
        try:
            rows = (
                session.query(PriceBar.adj_close, PriceBar.close)
                .filter(PriceBar.ticker == ticker_clean)
                .order_by(PriceBar.timestamp.desc())
                .limit(lookback_bars + 1)
                .all()
            )
            prices = [
                float(r[0] if (r[0] is not None and r[0] > 0) else r[1])
                for r in reversed(rows)
                if (r[0] is not None and r[0] > 0) or (r[1] is not None and r[1] > 0)
            ]
            if len(prices) >= 21:
                log_rets = [
                    math.log(prices[i] / prices[i - 1])
                    for i in range(1, len(prices))
                    if prices[i] > 0 and prices[i - 1] > 0
                ]
                if len(log_rets) >= 20:
                    mean_r = sum(log_rets) / len(log_rets)
                    var_r = sum((r - mean_r) ** 2 for r in log_rets) / (len(log_rets) - 1)
                    vol = math.sqrt(max(0.0, var_r))
                    if vol > 0:
                        return max(0.005, min(0.15, vol)), "sqlite_price_bars"
        finally:
            if own_session:
                session.close()
    except Exception:
        pass

    return DEFAULT_DAILY_VOLATILITY, "bist_default_proxy"


class StressTestingEngine:
    """
    Şirket Bilanço What-If Stres Testi ve Makro Şok Simülatörü.
    Finansal tablo verilerini tek doğruluk kaynağı olan SQLite `financial_statements`
    ve `backend.company_data` katmanından alır; statik bilanço kopyası barındırmaz.
    """

    # Şirkete özgü yapısal maruziyet katsayıları (finansal tablo verisi değil, yalnızca duyarlılık parametreleri)
    COMPANY_EXPOSURES: Dict[str, Dict[str, float]] = {
        "THYAO": {
            "fx_import_share": 0.42,            # Maliyetlerin %42'si döviz cinsinden (yakıt, kiralama)
            "net_fx_exposure": 28500000000.0,   # Net Döviz Pozisyonu: +₺28.5 Mrd (Doğal hedge)
            "floating_debt_share": 0.38,        # Kısa vadeli borçların %38'i değişken faizli
            "demand_elasticity": 0.85,          # Talep daralması hasılat esnekliği
            "variable_cogs_share": 0.72,        # Yakıt/operasyonel değişken maliyet payı
        },
        "KCHOL": {
            "fx_import_share": 0.35,
            "net_fx_exposure": 12400000000.0,   # +₺12.4 Mrd döviz pozisyonu
            "floating_debt_share": 0.32,
            "demand_elasticity": 0.78,
            "variable_cogs_share": 0.78,
        },
        "AGHOL": {
            "fx_import_share": 0.45,
            "net_fx_exposure": -14800000000.0,  # -₺14.8 Mrd (Döviz açığı / Eurobond riski)
            "floating_debt_share": 0.44,
            "demand_elasticity": 0.82,
            "variable_cogs_share": 0.80,
        },
        "BERA": {
            "fx_import_share": 0.48,
            "net_fx_exposure": -2150000000.0,   # -₺2.15 Mrd döviz açığı
            "floating_debt_share": 0.52,
            "demand_elasticity": 0.90,
            "variable_cogs_share": 0.76,
        },
        "PGSUS": {
            "fx_import_share": 0.46,
            "net_fx_exposure": 6200000000.0,    # +₺6.2 Mrd yabancı para gelir/pozisyon tamponu
            "floating_debt_share": 0.40,
            "demand_elasticity": 0.88,
            "variable_cogs_share": 0.74,
        },
    }

    # Hazır Ön Tanımlı Makro Şok Senaryoları
    PRESET_SCENARIOS: List[Dict[str, Any]] = [
        {
            "id": "lira_shock",
            "name": "Lira Devalüasyonu & Maliyet Sıçraması",
            "badge": "KUR VE ENFLASYON",
            "description": "USD/TRY kurunda ani %35 sıçrama, hammadde ithalat maliyetlerinde %25 artış ve 400 bps faiz artışı.",
            "cogs_increase_pct": 25.0,
            "fx_shock_pct": 35.0,
            "interest_rate_hike_bps": 400,
            "demand_contraction_pct": 5.0,
        },
        {
            "id": "global_recession",
            "name": "Küresel Durgunluk & Talep Çöküşü",
            "badge": "STAGFLASYON",
            "description": "Tüketici talebinde %20 sert daralma, ciro erimesi ve girdi maliyetlerinde %10 artış.",
            "cogs_increase_pct": 10.0,
            "fx_shock_pct": 15.0,
            "interest_rate_hike_bps": 200,
            "demand_contraction_pct": 20.0,
        },
        {
            "id": "liquidity_crunch",
            "name": "Aşırı Parasal Sıkılaşma & Kredi Şoku",
            "badge": "FAİZ KRİZİ",
            "description": "Politika faizinde 800 bps sert artış, rotatif kredilerde faiz patlaması ve talepte %12 düşüş.",
            "cogs_increase_pct": 15.0,
            "fx_shock_pct": 20.0,
            "interest_rate_hike_bps": 800,
            "demand_contraction_pct": 12.0,
        },
        {
            "id": "black_swan",
            "name": "Siyah Kuğu (Black Swan) Çoklu Kriz",
            "badge": "EKSTREM ŞOK",
            "description": "Kura %50 şok, girdi maliyetlerinde %40 artış, 1000 bps faiz artışı ve %25 talep kaybı.",
            "cogs_increase_pct": 40.0,
            "fx_shock_pct": 50.0,
            "interest_rate_hike_bps": 1000,
            "demand_contraction_pct": 25.0,
        },
    ]

    @classmethod
    def _build_profile_from_statements(
        cls,
        ticker_clean: str,
        statements: List[Dict[str, Any]],
        company_name: str,
        sector: str,
        market_cap: Optional[float] = None,
        daily_volatility: Optional[float] = None,
        volatility_source: str = "bist_default_proxy",
    ) -> Dict[str, Any]:
        """
        Builds a stress-test profile from statements using annualized flow items
        (including interim `costOfSales` and `financialExpense`), without hiding 0.0.
        """
        from backend.ratios import annualize_flow_item

        latest = statements[0]
        exp = cls.COMPANY_EXPOSURES.get(ticker_clean, {})

        base_rev, _, _ = annualize_flow_item(statements, 0, "net_satislar", "revenue")
        base_ebitda, _, _ = annualize_flow_item(statements, 0, "favok", "ebitda")
        base_net, _, _ = annualize_flow_item(statements, 0, "net_kar", "netIncome")

        cur_assets = _pick_float(latest, "donen_varliklar", "currentAssets", default=0.0)
        tot_assets = _pick_float(latest, "toplam_varliklar", "totalAssets", default=0.0)
        st_liab = _pick_float(latest, "kisa_vadeli_yuk", "shortTermLiab", default=0.0)
        lt_liab = _pick_float(latest, "uzun_vadeli_yuk", "longTermLiab", default=0.0)
        equity = _pick_float(latest, "ozkaynaklar", "equity", default=0.0)

        # Derive COGS explicitly (ANNUALIZED for interim periods!) if present, else infer from revenue - EBITDA
        raw_cogs = latest.get("satislarin_maliyeti", latest.get("costOfSales"))
        if raw_cogs is not None:
            ann_cogs, _, _ = annualize_flow_item(statements, 0, "satislarin_maliyeti", "costOfSales")
            base_cogs = abs(ann_cogs)
        elif base_rev > 0:
            base_cogs = max(0.0, base_rev - max(0.0, base_ebitda)) if base_ebitda > 0 else (base_rev * 0.75)
        else:
            base_cogs = 0.0

        # Derive financial expense explicitly (ANNUALIZED for interim periods!) if present
        raw_fin = latest.get("finansman_gideri", latest.get("financialExpense"))
        if raw_fin is not None:
            ann_fin, _, _ = annualize_flow_item(statements, 0, "finansman_gideri", "financialExpense")
            base_fin = abs(ann_fin)
        else:
            total_debt = st_liab + lt_liab
            base_fin = (total_debt * 0.04) if total_debt > 0 else (base_rev * 0.05)

        base_cr = round(cur_assets / st_liab, 2) if st_liab > 0 else 0.0

        return {
            "name": company_name,
            "sector": sector,
            "data_source": "database_statements",
            "latest_period": str(latest.get("period", "")),
            "base_revenue": base_rev,
            "base_cost_of_sales": base_cogs,
            "base_ebitda": base_ebitda,
            "base_financial_exp": base_fin,
            "base_net_income": base_net,
            "current_assets": cur_assets,
            "total_assets": tot_assets,
            "equity": equity,
            "short_term_liab": st_liab,
            "base_current_ratio": base_cr,
            "market_cap": market_cap,
            "daily_volatility": daily_volatility if daily_volatility is not None else DEFAULT_DAILY_VOLATILITY,
            "volatility_source": volatility_source,
            "fx_import_share": float(exp.get("fx_import_share", 0.35)),
            "net_fx_exposure": float(exp.get("net_fx_exposure", 0.0)),
            "floating_debt_share": float(exp.get("floating_debt_share", 0.35)),
            "demand_elasticity": float(exp.get("demand_elasticity", 0.85)),
            "variable_cogs_share": float(exp.get("variable_cogs_share", 0.75)),
        }

    @classmethod
    def _resolve_profile(cls, ticker_clean: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """
        Resolves company stress profile with DB-first Single Source of Truth priority:
          1. SQLite `financial_statements` (live / canonical seeded / user-uploaded statements)
          2. `backend.company_data.get_company_data` canonical fallback
        Market cap & historical volatility are resolved from shared `company_data` & `price_bars`.
        """
        from backend.company_data import (
            get_company_data,
            get_company_meta,
            resolve_latest_price,
        )

        meta = get_company_meta(ticker_clean, db=db)
        live_price, _, _ = resolve_latest_price(ticker_clean, db=db, fallback_price=meta["price"])
        market_cap = float(live_price) * float(meta["shares"])
        daily_vol, vol_source = _estimate_historical_daily_vol(ticker_clean, db=db)

        # 1. Try SQLite DB statements first
        try:
            from backend.database import SessionLocal
            from backend.models import FinancialStatement

            own_session = db is None
            session = db if db is not None else SessionLocal()
            try:
                rows = (
                    session.query(FinancialStatement)
                    .filter(FinancialStatement.ticker == ticker_clean)
                    .order_by(FinancialStatement.period_end_date.desc())
                    .all()
                )
                if rows:
                    stmts = [
                        {
                            "period": r.period,
                            "donen_varliklar": r.donen_varliklar,
                            "duran_varliklar": r.duran_varliklar,
                            "toplam_varliklar": r.toplam_varliklar,
                            "kisa_vadeli_yuk": r.kisa_vadeli_yuk,
                            "uzun_vadeli_yuk": r.uzun_vadeli_yuk,
                            "ozkaynaklar": r.ozkaynaklar,
                            "net_satislar": r.net_satislar,
                            "favok": r.favok,
                            "net_kar": r.net_kar,
                        }
                        for r in rows
                    ]
                    return cls._build_profile_from_statements(
                        ticker_clean=ticker_clean,
                        statements=stmts,
                        company_name=meta["name"],
                        sector=meta["sector"],
                        market_cap=market_cap,
                        daily_volatility=daily_vol,
                        volatility_source=vol_source,
                    )
            finally:
                if own_session:
                    session.close()
        except Exception:
            pass

        # 2. Shared single-source-of-truth company_data fallback (canonical statements or generic)
        c_data = get_company_data(ticker_clean, db=db)
        stmts = c_data.get("statements") if c_data else []
        out = cls._build_profile_from_statements(
            ticker_clean=ticker_clean,
            statements=stmts,
            company_name=c_data.get("name", meta["name"]),
            sector=c_data.get("sector", meta["sector"]),
            market_cap=market_cap,
            daily_volatility=daily_vol,
            volatility_source=vol_source,
        )
        out["data_source"] = "company_data_fallback"
        return out

    @classmethod
    def simulate_stress_scenario(
        cls,
        ticker: str = "THYAO",
        cogs_increase_pct: float = 0.0,
        fx_shock_pct: float = 0.0,
        interest_rate_hike_bps: float = 0.0,
        demand_contraction_pct: float = 0.0,
        db: Optional[Session] = None,
        profile_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Girdi makro parametreleri doğrultusunda şirketin gelir tablosu,
        FAVÖK / Net Kâr muhasebe köprüsü ve kâr erime şelalesini (Waterfall) simüle eder.
        """
        from backend.company_data import normalize_ticker_symbol

        ticker_clean = normalize_ticker_symbol(ticker)
        prof = profile_override if profile_override is not None else cls._resolve_profile(ticker_clean, db=db)

        base_rev = _pick_float(prof, "base_revenue", default=0.0)
        base_cogs = _pick_float(prof, "base_cost_of_sales", default=0.0)
        base_ebitda = _pick_float(prof, "base_ebitda", default=0.0)
        base_fin = _pick_float(prof, "base_financial_exp", default=0.0)
        base_net = _pick_float(prof, "base_net_income", default=0.0)
        cur_assets = _pick_float(prof, "current_assets", default=0.0)
        st_liab = _pick_float(prof, "short_term_liab", default=0.0)
        base_cr = _pick_float(
            prof,
            "base_current_ratio",
            default=(round(cur_assets / st_liab, 2) if st_liab > 0 else 0.0),
        )
        variable_cogs_share = max(0.0, min(1.0, _pick_float(prof, "variable_cogs_share", default=0.75)))
        tax_rate = max(0.0, min(0.5, _pick_float(prof, "tax_rate", default=CORPORATE_TAX_RATE)))

        # 1. Talep / Ciro Daralması Şoku (Değişken COGS hacimle orantılı azaltılır)
        effective_demand_drop = max(-1.0, min(1.0, (demand_contraction_pct / 100.0) * _pick_float(prof, "demand_elasticity", default=0.85)))
        volume_factor = max(0.0, 1.0 - effective_demand_drop)
        revenue_change = -base_rev * effective_demand_drop
        stressed_rev = max(0.0, base_rev + revenue_change)
        actual_revenue_change = stressed_rev - base_rev

        variable_cogs = base_cogs * variable_cogs_share
        fixed_cogs = base_cogs - variable_cogs
        volume_adjusted_cogs = max(0.0, fixed_cogs + variable_cogs * volume_factor)
        volume_cogs_savings = base_cogs - volume_adjusted_cogs  # Pozitif değer: daralmada tasarruf edilen değişken maliyet
        # Talep daralmasının Brüt Kâr / FAVÖK üzerindeki net katkı payı etkisi
        net_demand_impact = actual_revenue_change + volume_cogs_savings

        # 2. Birim Satış Maliyeti & İthal Girdi Kur Şoku (Hacim-düzeltilmiş COGS üzerine uygulanır)
        fx_cogs_multiplier = (fx_shock_pct / 100.0) * _pick_float(prof, "fx_import_share", default=0.35)
        total_cost_inflation = (cogs_increase_pct / 100.0) + fx_cogs_multiplier
        raw_cogs_inflation = volume_adjusted_cogs * total_cost_inflation
        stressed_cogs = max(0.0, volume_adjusted_cogs + raw_cogs_inflation)
        cogs_inflation_impact = stressed_cogs - volume_adjusted_cogs

        # 3. Yabancı Para Net Pozisyonu Kur Şoku (Kambiyo Kâr / Zararı)
        fx_gain_loss = _pick_float(prof, "net_fx_exposure", default=0.0) * (fx_shock_pct / 100.0)

        # 4. Politika Faizi Artışı Finansman Gideri Şoku
        floating_debt_amount = st_liab * _pick_float(prof, "floating_debt_share", default=0.35)
        interest_impact = floating_debt_amount * (interest_rate_hike_bps / 10000.0)
        stressed_fin = max(0.0, base_fin + interest_impact)
        actual_interest_impact = stressed_fin - base_fin

        # 5. Muhasebe Tutarlı Brüt Kâr, FAVÖK, EBT ve %25 Kurumlar Vergisi Kalkanı ile Net Kâr
        base_gp = base_rev - base_cogs
        stressed_gp = stressed_rev - stressed_cogs
        delta_gp = stressed_gp - base_gp  # == net_demand_impact - cogs_inflation_impact

        # Kısa vadeli şokta sabit faaliyet gideri ve amortisman sabit kaldığından ΔFAVÖK = ΔBrüt Kâr
        delta_ebitda = delta_gp
        stressed_ebitda = base_ebitda + delta_ebitda

        # Vergi Öncesi Kâr (EBT) değişimi = ΔFAVÖK + Kambiyo Kâr/Zararı - Faiz Gideri Artışı
        delta_ebt = delta_ebitda + fx_gain_loss - actual_interest_impact
        # %25 Kurumlar Vergisi kalkanı (kâr düşüşünde vergi azalır -> pozitif kalkan; kâr artışında vergi gideri doğar)
        tax_shield_impact = -delta_ebt * tax_rate
        total_net_impact = delta_ebt + tax_shield_impact  # == delta_ebt * (1 - tax_rate)
        stressed_net = base_net + total_net_impact

        # Cari Oran Şoku
        stressed_cur_assets = max(0.0, cur_assets * (1.0 - max(0.0, effective_demand_drop) * 0.5))
        stressed_st_liab = max(0.0, st_liab + max(0.0, actual_interest_impact))
        stressed_cr = round(stressed_cur_assets / stressed_st_liab, 2) if stressed_st_liab > 0 else base_cr

        # Stres Altında %99 VaR ve Expected Shortfall (CVaR)
        # Kârın sıfıra yakınsadığı noktada riskin sıfırlanmasını önlemek için
        # Piyasa Değeri (veya bilanço ölçeği) × Tarihsel Günlük Volatilite × Stres Volatilite Çarpanı kullanılır.
        raw_mcap = prof.get("market_cap")
        if raw_mcap is not None:
            exposure_base = max(0.0, float(raw_mcap))
        else:
            exposure_base = max(
                abs(_pick_float(prof, "equity", default=0.0)),
                abs(_pick_float(prof, "total_assets", default=0.0)) * 0.5,
                abs(base_rev),
            )
        daily_vol = max(0.0, _pick_float(prof, "daily_volatility", default=DEFAULT_DAILY_VOLATILITY))
        vol_multiplier = 1.0 + (
            abs(fx_shock_pct)
            + abs(cogs_increase_pct)
            + abs(interest_rate_hike_bps) / 100.0
            + abs(demand_contraction_pct)
        ) / 80.0
        stressed_daily_vol = daily_vol * vol_multiplier
        stressed_var_99 = min(exposure_base, exposure_base * Z_SCORE_99 * stressed_daily_vol) if exposure_base > 0 else 0.0
        stressed_cvar_99 = min(exposure_base, stressed_var_99 * 1.25) if exposure_base > 0 else 0.0

        # Yüzdesel Değişimler (ZeroDivisionError korumalı)
        net_diff_pct = _safe_pct_change(stressed_net, base_net)
        ebitda_diff_pct = _safe_pct_change(stressed_ebitda, base_ebitda)

        # Stres Durumu Sınıflandırması
        if stressed_net < 0:
            stress_status = "AĞIR ZARAR BÖLGESİ (CRITICAL)"
            stress_badge_class = "negative"
        elif net_diff_pct <= -50.0:
            stress_status = "YÜKSEK BASKI ALTINDA (HIGH RISK)"
            stress_badge_class = "negative"
        elif net_diff_pct < -20.0:
            stress_status = "ORTA SEVİYE ERİME (MODERATE)"
            stress_badge_class = "warning"
        else:
            stress_status = "DAYANIKLI / SAĞLAM (RESILIENT)"
            stress_badge_class = "positive"

        # 6. Kâr Erimesi Şelale (Waterfall) Grafiği Veri Seti (Vergi sonrası bileşenler toplamı = Stres Sonrası Net Kâr)
        after_tax_mult = 1.0 - tax_rate
        waterfall_labels = [
            "Başlangıç Net Kâr",
            "Ciro / Talep Daralması (Net)",
            "Maliyet & Girdi Şoku (Net)",
            "Kur / Kambiyo Etkisi (Net)",
            "Faiz & Finansman Şoku (Net)",
            "Stres Sonrası Net Kâr",
        ]

        waterfall_values = [
            round(base_net / 1e9, 2),
            round((net_demand_impact * after_tax_mult) / 1e9, 2),
            round((-cogs_inflation_impact * after_tax_mult) / 1e9, 2),
            round((fx_gain_loss * after_tax_mult) / 1e9, 2),
            round((-actual_interest_impact * after_tax_mult) / 1e9, 2),
            round(stressed_net / 1e9, 2),
        ]

        waterfall_measures = [
            "absolute",
            "relative",
            "relative",
            "relative",
            "relative",
            "total",
        ]

        # 7. Simülasyon Öncesi vs Sonrası Karşılaştırma Matrisi (tümü ZeroDivisionError korumalı)
        matrix_rows = [
            {
                "metric": "Satış Hasılatı (Ciro)",
                "base_val": round(base_rev / 1e9, 2),
                "stressed_val": round(stressed_rev / 1e9, 2),
                "diff_val": round((stressed_rev - base_rev) / 1e9, 2),
                "diff_pct": _safe_pct_change(stressed_rev, base_rev),
                "unit": "₺ Milyar",
                "is_ratio": False,
            },
            {
                "metric": "Satışların Maliyeti (-)",
                "base_val": round(base_cogs / 1e9, 2),
                "stressed_val": round(stressed_cogs / 1e9, 2),
                "diff_val": round((stressed_cogs - base_cogs) / 1e9, 2),
                "diff_pct": _safe_pct_change(stressed_cogs, base_cogs),
                "unit": "₺ Milyar",
                "is_ratio": False,
            },
            {
                "metric": "Brüt Kâr",
                "base_val": round(base_gp / 1e9, 2),
                "stressed_val": round(stressed_gp / 1e9, 2),
                "diff_val": round((stressed_gp - base_gp) / 1e9, 2),
                "diff_pct": _safe_pct_change(stressed_gp, base_gp),
                "unit": "₺ Milyar",
                "is_ratio": False,
            },
            {
                "metric": "FAVÖK (EBITDA)",
                "base_val": round(base_ebitda / 1e9, 2),
                "stressed_val": round(stressed_ebitda / 1e9, 2),
                "diff_val": round(delta_ebitda / 1e9, 2),
                "diff_pct": ebitda_diff_pct,
                "unit": "₺ Milyar",
                "is_ratio": False,
            },
            {
                "metric": "Finansman & Faiz Gideri",
                "base_val": round(base_fin / 1e9, 2),
                "stressed_val": round(stressed_fin / 1e9, 2),
                "diff_val": round(actual_interest_impact / 1e9, 2),
                "diff_pct": _safe_pct_change(stressed_fin, base_fin),
                "unit": "₺ Milyar",
                "is_ratio": False,
            },
            {
                "metric": "Net Dönem Kârı / Zararı",
                "base_val": round(base_net / 1e9, 2),
                "stressed_val": round(stressed_net / 1e9, 2),
                "diff_val": round(total_net_impact / 1e9, 2),
                "diff_pct": net_diff_pct,
                "unit": "₺ Milyar",
                "is_ratio": False,
                "is_primary": True,
            },
            {
                "metric": "Cari Oran (Likidite Güvencesi)",
                "base_val": base_cr,
                "stressed_val": stressed_cr,
                "diff_val": round(stressed_cr - base_cr, 2),
                "diff_pct": _safe_pct_change(stressed_cr, base_cr),
                "unit": "x",
                "is_ratio": True,
            },
        ]

        return {
            "ticker": ticker_clean,
            "company_name": prof.get("name", f"{ticker_clean} A.Ş."),
            "sector": prof.get("sector", "BIST Genel"),
            "data_source": prof.get("data_source", "database_statements"),
            "inputs": {
                "cogs_increase_pct": cogs_increase_pct,
                "fx_shock_pct": fx_shock_pct,
                "interest_rate_hike_bps": interest_rate_hike_bps,
                "demand_contraction_pct": demand_contraction_pct,
            },
            "kpis": {
                "base_net_income": round(base_net / 1e9, 2),
                "base_net_income_raw": base_net,
                "stressed_net_income": round(stressed_net / 1e9, 2),
                "stressed_net_income_raw": stressed_net,
                "net_income_diff": round(total_net_impact / 1e9, 2),
                "net_income_diff_pct": net_diff_pct,
                "base_ebitda": round(base_ebitda / 1e9, 2),
                "base_ebitda_raw": base_ebitda,
                "stressed_ebitda": round(stressed_ebitda / 1e9, 2),
                "stressed_ebitda_raw": stressed_ebitda,
                "ebitda_diff_raw": delta_ebitda,
                "ebitda_diff_pct": ebitda_diff_pct,
                "ebt_diff_raw": delta_ebt,
                "tax_rate": tax_rate,
                "tax_shield_raw": tax_shield_impact,
                "tax_shield": round(tax_shield_impact / 1e9, 2),
                "variable_cogs_savings_raw": volume_cogs_savings,
                "base_current_ratio": base_cr,
                "stressed_current_ratio": stressed_cr,
                "stressed_var_99": round(stressed_var_99 / 1e9, 2),
                "stressed_var_99_raw": round(stressed_var_99, 2),
                "stressed_cvar_99": round(stressed_cvar_99 / 1e9, 2),
                "stressed_cvar_99_raw": round(stressed_cvar_99, 2),
                "var_exposure_base_raw": round(exposure_base, 2),
                "daily_volatility_pct": round(daily_vol * 100.0, 2),
                "stressed_daily_volatility_pct": round(stressed_daily_vol * 100.0, 2),
                "volatility_source": prof.get("volatility_source", "bist_default_proxy"),
                "liquidity_status": (
                    "STABLE"
                    if stressed_net > 0 and stressed_cr >= 1.0
                    else ("PRESSURED" if stressed_net > 0 else "DISTRESSED")
                ),
                "stress_status": stress_status,
                "stress_badge_class": stress_badge_class,
            },
            "exposures": {
                "net_fx_exposure_billion": round(_pick_float(prof, "net_fx_exposure", default=0.0) / 1e9, 2),
                "fx_import_share_pct": round(_pick_float(prof, "fx_import_share", default=0.35) * 100, 1),
                "floating_debt_share_pct": round(_pick_float(prof, "floating_debt_share", default=0.35) * 100, 1),
                "demand_elasticity": _pick_float(prof, "demand_elasticity", default=0.85),
                "variable_cogs_share_pct": round(variable_cogs_share * 100, 1),
                "corporate_tax_rate_pct": round(tax_rate * 100, 1),
            },
            "waterfall": {
                "labels": waterfall_labels,
                "values": waterfall_values,
                "measures": waterfall_measures,
            },
            "comparison_matrix": matrix_rows,
            "presets": cls.PRESET_SCENARIOS,
        }
