"""
QuantFlux Piotroski F-Score & Altman Z''-Score Quantitative Scoring Engine (v3.2)
Evaluates financial statement quality, insolvency/distress risk, and operational health
specifically calibrated for BIST equities and Emerging Markets.
Includes full transparency on proxy estimations (CFO, EBIT, Retained Earnings)
and missing dilution/share-count data handling.
"""

from typing import Any, Dict, List, Optional

from backend.ratios import annualize_flow_item


class BalanceSheetScoringEngine:
    """
    Piotroski F-Score ve Altman Z''-Score hesaplama motoru.
    """

    @staticmethod
    def calculate_piotroski_f_score(statements: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Piotroski F-Score hesaplaması (9 kriter üzerinden).
        - Gerçek faaliyet nakit akışı (CFO) yoksa FAVÖK proxy kullanıldığı açıkça raporlanır.
        - Hisse seyrelmesi (pay adedi) verisi yoksa crit_7 otomatik True sayılmaz;
          'unavailable' olarak işaretlenir ve değerlendirilen azami puan (max_score) buna göre ayarlanır.
        - Gerçek brüt kâr verisi yoksa sabit 0.28 proxy ile bedava +1 puan verilmez;
          crit_8 'unavailable' (None) olarak işaretlenir ve max_score dinamik ölçeklenir.
        """
        if not statements or len(statements) == 0:
            return {
                "score": 0,
                "max_score": 9,
                "evaluated_criteria": 0,
                "full_scale_max": 9,
                "percentage": 0,
                "verdict": "Yetersiz Veri",
                "badge_color": "rose",
                "assumptions": {},
                "categories": {},
            }

        latest = statements[0]
        has_prev = len(statements) > 1
        prev = statements[1] if has_prev else latest

        # Temel veriler - Cari Dönem (t)
        ca_t = float(latest.get("donen_varliklar", latest.get("currentAssets", 0.0)) or 0.0)
        fa_t = float(latest.get("duran_varliklar", latest.get("fixedAssets", 0.0)) or 0.0)
        ta_t = float(latest.get("toplam_varliklar", latest.get("totalAssets", 0.0)) or 0.0) or (ca_t + fa_t)
        stl_t = float(latest.get("kisa_vadeli_yuk", latest.get("shortTermLiab", 0.0)) or 0.0)
        ltl_t = float(latest.get("uzun_vadeli_yuk", latest.get("longTermLiab", 0.0)) or 0.0)

        # Gelir tablosu akım kalemleri yıllıklandırılmış (elma-elma kıyaslama için)
        rev_t, _, _ = annualize_flow_item(statements, 0, "net_satislar", "revenue")
        ebitda_t, _, _ = annualize_flow_item(statements, 0, "favok", "ebitda")
        ni_t, _, ni_factor_t = annualize_flow_item(statements, 0, "net_kar", "netIncome")

        gp_t_raw = latest.get("brut_kar", latest.get("grossProfit"))

        # Temel veriler - Önceki Dönem (t-1)
        ca_p = float(prev.get("donen_varliklar", prev.get("currentAssets", 0.0)) or 0.0)
        fa_p = float(prev.get("duran_varliklar", prev.get("fixedAssets", 0.0)) or 0.0)
        ta_p = float(prev.get("toplam_varliklar", prev.get("totalAssets", 0.0)) or 0.0) or (ca_p + fa_p)
        stl_p = float(prev.get("kisa_vadeli_yuk", prev.get("shortTermLiab", 0.0)) or 0.0)
        ltl_p = float(prev.get("uzun_vadeli_yuk", prev.get("longTermLiab", 0.0)) or 0.0)

        if has_prev:
            rev_p, _, _ = annualize_flow_item(statements, 1, "net_satislar", "revenue")
            ni_p, _, ni_factor_p = annualize_flow_item(statements, 1, "net_kar", "netIncome")
            gp_p_raw = prev.get("brut_kar", prev.get("grossProfit"))
        else:
            rev_p, ni_p = rev_t, ni_t
            gp_p_raw = gp_t_raw

        gross_profit_data_available = (gp_t_raw is not None) and (not has_prev or gp_p_raw is not None)
        if gross_profit_data_available:
            gp_t, _, _ = annualize_flow_item(statements, 0, "brut_kar", "grossProfit")
            gp_p, _, _ = annualize_flow_item(statements, 1, "brut_kar", "grossProfit") if has_prev else (gp_t, "", 1.0)
        else:
            gp_t = None
            gp_p = None

        # -------------------------------------------------------------
        # 1. KÂRLILIK KRİTERLERİ (PROFITABILITY - 4 Puan)
        # -------------------------------------------------------------
        roa_t = (ni_t / ta_t) if ta_t > 0 else 0.0
        roa_p = (ni_p / ta_p) if ta_p > 0 else 0.0

        # Faaliyet Nakit Akışı (CFO): Gerçek veri varsa onu kullan, yoksa FAVÖK proxy + şeffaf işaretleme
        reported_cfo = latest.get(
            "faaliyet_nakit_akisi",
            latest.get("isletme_nakit_akisi", latest.get("operatingCashFlow", latest.get("cfo"))),
        )
        if reported_cfo is not None:
            cfo_t = float(reported_cfo) * ni_factor_t
            cfo_is_proxy = False
            cfo_source = "reported"
            cfo_note = "Raporlanan Faaliyet Nakit Akışı (CFO)"
        elif ebitda_t > 0:
            cfo_t = ebitda_t * 0.95
            cfo_is_proxy = True
            cfo_source = "ebitda_proxy"
            cfo_note = "Nakit akış tablosu bulunmadığından CFO = 0.95 × FAVÖK (proxy) olarak tahmin edildi."
        else:
            cfo_t = ni_t * 1.15
            cfo_is_proxy = True
            cfo_source = "net_income_proxy"
            cfo_note = "Nakit akış tablosu ve pozitif FAVÖK bulunmadığından CFO = 1.15 × Net Kâr (proxy) olarak tahmin edildi."

        crit_1 = ni_t > 0
        crit_2 = cfo_t > 0
        crit_3 = (roa_t >= roa_p) if has_prev else (roa_t > 0)
        crit_4 = cfo_t > ni_t

        prof_score = int(crit_1) + int(crit_2) + int(crit_3) + int(crit_4)

        # -------------------------------------------------------------
        # 2. KALDIRAÇ, LİKİDİTE VE FON KAYNAĞI (LEVERAGE/LIQUIDITY - 2 veya 3 Puan)
        # -------------------------------------------------------------
        lev_t = (ltl_t / ta_t) if ta_t > 0 else 0.0
        lev_p = (ltl_p / ta_p) if ta_p > 0 else 0.0

        cr_t = (ca_t / stl_t) if stl_t > 0 else 0.0
        cr_p = (ca_p / stl_p) if stl_p > 0 else 0.0

        crit_5 = (lev_t <= lev_p) if has_prev else (lev_t < 0.45)
        crit_6 = (cr_t >= cr_p) if has_prev else (cr_t >= 1.0)

        # 7. Hisse Seyrelmesi / Dilution: Veri yoksa otomatik True SAYMA!
        shares_t = latest.get("odenmis_sermaye", latest.get("shares_outstanding", latest.get("shares")))
        shares_p = prev.get("odenmis_sermaye", prev.get("shares_outstanding", prev.get("shares"))) if has_prev else None

        if shares_t is not None and shares_p is not None and float(shares_p) > 0:
            st_val = float(shares_t)
            sp_val = float(shares_p)
            dilution_data_available = True
            crit_7: Optional[bool] = st_val <= sp_val
            crit_7_status = "passed" if crit_7 else "failed"
            if crit_7:
                crit_7_val_str = "Seyrelme Yok"
            else:
                dil_pct = ((st_val - sp_val) / sp_val) * 100.0
                crit_7_val_str = f"+%{dil_pct:.1f} İhraç"
            lev_max = 3
        else:
            dilution_data_available = False
            crit_7 = None
            crit_7_status = "unavailable"
            crit_7_val_str = "Veri Yok (Hariç)"
            lev_max = 2

        lev_score = int(crit_5) + int(crit_6) + (int(crit_7) if crit_7 is not None else 0)

        # -------------------------------------------------------------
        # 3. OPERASYONEL VERİMLİLİK (EFFICIENCY - 1 veya 2 Puan)
        # -------------------------------------------------------------
        at_t = (rev_t / ta_t) if ta_t > 0 else 0.0
        at_p = (rev_p / ta_p) if ta_p > 0 else 0.0

        # 8. Brüt Kâr Marjı Artışı: Gerçek brüt kâr verisi yoksa sabit 0.28 proxy ile bedava +1 puan VERME!
        if gross_profit_data_available and gp_t is not None:
            gm_t: Optional[float] = (gp_t / rev_t) if rev_t > 0 else 0.0
            gm_p: Optional[float] = (gp_p / rev_p) if (has_prev and gp_p is not None and rev_p > 0) else 0.0
            crit_8: Optional[bool] = (gm_t >= gm_p) if has_prev else (gm_t > 0.15)
            crit_8_status = "passed" if crit_8 else "failed"
            crit_8_val_str = f"%{(gm_t * 100):.1f}"
            eff_max = 2
        else:
            gm_t = None
            gm_p = None
            crit_8 = None
            crit_8_status = "unavailable"
            crit_8_val_str = "Veri Yok (Hariç)"
            eff_max = 1

        crit_9 = (at_t >= at_p) if has_prev else (at_t > 0.30)

        eff_score = (int(crit_8) if crit_8 is not None else 0) + int(crit_9)

        total_score = prof_score + lev_score + eff_score
        evaluated_max = 4 + lev_max + eff_max  # 7, 8 veya 9 (eksik crit_7 / crit_8 hariç tutulur)
        pct = int(round((total_score / evaluated_max) * 100)) if evaluated_max > 0 else 0

        if pct >= 80:
            verdict = "Mükemmel Finansal Sağlık"
            badge_color = "emerald"
        elif pct >= 55:
            verdict = "Sağlıklı / Dengeli Bilanço"
            badge_color = "cyan"
        else:
            verdict = "Zayıf / Finansal Bozulma Riski"
            badge_color = "rose"

        cfo_label_suffix = " (FAVÖK Proxy)" if cfo_is_proxy else ""

        return {
            "score": total_score,
            "max_score": evaluated_max,
            "evaluated_criteria": evaluated_max,
            "full_scale_max": 9,
            "percentage": pct,
            "verdict": verdict,
            "badge_color": badge_color,
            "assumptions": {
                "cfo_is_proxy": cfo_is_proxy,
                "cfo_source": cfo_source,
                "cfo_note": cfo_note,
                "gross_profit_data_available": gross_profit_data_available,
                "gross_profit_is_proxy": False,
                "gross_profit_note": (
                    "Raporlanan brüt kâr verisi ile doğrulandı."
                    if gross_profit_data_available
                    else "Gerçek brüt kâr verisi bulunmadığından sabit proxy kullanılmadı; crit_8 'unavailable' işaretlenerek puanlamadan hariç tutuldu."
                ),
                "dilution_data_available": dilution_data_available,
                "dilution_note": (
                    "Ödenmiş sermaye / hisse adedi verisi ile doğrulandı."
                    if dilution_data_available
                    else "Hisse adedi/sermaye artırımı verisi bulunmadığından crit_7 otomatik geçerli sayılmadı ve puanlamadan hariç tutuldu."
                ),
            },
            "categories": {
                "profitability": {
                    "name": "Kârlılık Kriterleri",
                    "score": prof_score,
                    "max": 4,
                    "items": [
                        {
                            "name": "Net Kâr Pozitif",
                            "passed": crit_1,
                            "status": "passed" if crit_1 else "failed",
                            "is_proxy": False,
                            "value": f"₺{(ni_t / 1e9):.1f} Mrd",
                        },
                        {
                            "name": f"Faaliyet Nakit Akışı Pozitif (CFO > 0){cfo_label_suffix}",
                            "passed": crit_2,
                            "status": "passed" if crit_2 else "failed",
                            "is_proxy": cfo_is_proxy,
                            "value": f"₺{(cfo_t / 1e9):.1f} Mrd" + ("*" if cfo_is_proxy else ""),
                        },
                        {
                            "name": "Aktif Kârlılığı Artışı (ΔROA ≥ 0)",
                            "passed": crit_3,
                            "status": "passed" if crit_3 else "failed",
                            "is_proxy": False,
                            "value": f"%{(roa_t * 100):.1f}",
                        },
                        {
                            "name": f"Kâr Kalitesi (CFO > Net Kâr){cfo_label_suffix}",
                            "passed": crit_4,
                            "status": "passed" if crit_4 else "failed",
                            "is_proxy": cfo_is_proxy,
                            "value": ("CFO > Kâr" if crit_4 else "CFO ≤ Kâr") + (" (Proxy)" if cfo_is_proxy else ""),
                        },
                    ],
                },
                "leverage": {
                    "name": "Kaldıraç & Likidite",
                    "score": lev_score,
                    "max": lev_max,
                    "items": [
                        {
                            "name": "Uzun Vadeli Kaldıraç Azalışı (ΔKaldıraç ≤ 0)",
                            "passed": crit_5,
                            "status": "passed" if crit_5 else "failed",
                            "is_proxy": False,
                            "value": f"%{(lev_t * 100):.1f}",
                        },
                        {
                            "name": "Cari Oran İyileşmesi (ΔCari Oran ≥ 0)",
                            "passed": crit_6,
                            "status": "passed" if crit_6 else "failed",
                            "is_proxy": False,
                            "value": f"{cr_t:.2f}x",
                        },
                        {
                            "name": "Hisse Seyrelmesi Yok (Sermaye İhracı Kontrolü)",
                            "passed": crit_7,
                            "status": crit_7_status,
                            "is_proxy": False,
                            "data_available": dilution_data_available,
                            "value": crit_7_val_str,
                        },
                    ],
                },
                "efficiency": {
                    "name": "Operasyonel Verimlilik",
                    "score": eff_score,
                    "max": eff_max,
                    "items": [
                        {
                            "name": "Brüt Kâr Marjı Artışı (ΔBrüt Marj ≥ 0)",
                            "passed": crit_8,
                            "status": crit_8_status,
                            "is_proxy": False,
                            "data_available": gross_profit_data_available,
                            "value": crit_8_val_str,
                        },
                        {
                            "name": "Aktif Devir Hızı Artışı (ΔDevir Hızı ≥ 0)",
                            "passed": crit_9,
                            "status": "passed" if crit_9 else "failed",
                            "is_proxy": False,
                            "value": f"{at_t:.2f}x",
                        },
                    ],
                },
            },
        }

    @staticmethod
    def calculate_altman_z_score(statements: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Altman Z''-Score (Gelişmekte Olan Piyasalar / Emerging Markets Modeli):
        Z'' = 6.56 * X1 + 3.26 * X2 + 6.72 * X3 + 1.05 * X4
          X1 = Net İşletme Sermayesi / Toplam Aktif
          X2 = Geçmiş Yıl Kârları (veya yoksa Özkaynaklar proxy) / Toplam Aktif
          X3 = Yıllıklandırılmış Esas Faaliyet Kârı (EBIT, yoksa FAVÖK proxy) / Toplam Aktif
          X4 = Özkaynak Defter Değeri / Toplam Yükümlülükler
        """
        if not statements or len(statements) == 0:
            return {"z_score": 0.0, "zone": "Distress", "zone_tr": "Belirsiz", "color": "rose", "assumptions": {}}

        latest = statements[0]

        ca = float(latest.get("donen_varliklar", latest.get("currentAssets", 0.0)) or 0.0)
        fa = float(latest.get("duran_varliklar", latest.get("fixedAssets", 0.0)) or 0.0)
        ta = float(latest.get("toplam_varliklar", latest.get("totalAssets", 0.0)) or 0.0) or (ca + fa)
        stl = float(latest.get("kisa_vadeli_yuk", latest.get("shortTermLiab", 0.0)) or 0.0)
        ltl = float(latest.get("uzun_vadeli_yuk", latest.get("longTermLiab", 0.0)) or 0.0)
        eq = float(latest.get("ozkaynaklar", latest.get("equity", 0.0)) or 0.0)
        total_liab = stl + ltl

        if ta <= 0:
            return {"z_score": 0.0, "zone": "Distress", "zone_tr": "Hesaplanamadı", "color": "rose", "assumptions": {}}

        # X1: Net İşletme Sermayesi / Toplam Aktif
        net_working_capital = ca - stl
        x1 = net_working_capital / ta

        # X2: Geçmiş Yıl Kârları / Toplam Aktif (yoksa Özkaynak proxy)
        retained_raw = latest.get("gecmis_yil_karlari", latest.get("retainedEarnings"))
        if retained_raw is not None:
            x2 = float(retained_raw) / ta
            x2_is_proxy = False
            x2_source = "reported_retained_earnings"
        else:
            x2 = eq / ta
            x2_is_proxy = True
            x2_source = "equity_proxy"

        # X3: Yıllıklandırılmış EBIT / Toplam Aktif (Esas Faaliyet Kârı yoksa FAVÖK proxy)
        op_raw = latest.get("esas_faaliyet_kari", latest.get("operatingProfit"))
        if op_raw is not None:
            ebit, _, _ = annualize_flow_item(statements, 0, "esas_faaliyet_kari", "operatingProfit")
            x3_is_proxy = False
            x3_source = "reported_ebit"
        else:
            ebitda_ann, _, _ = annualize_flow_item(statements, 0, "favok", "ebitda")
            ni_ann, _, _ = annualize_flow_item(statements, 0, "net_kar", "netIncome")
            ebit = ebitda_ann if ebitda_ann != 0 else (ni_ann * 1.2)
            x3_is_proxy = True
            x3_source = "ebitda_proxy"
        x3 = ebit / ta

        # X4: Özkaynak / Toplam Yükümlülükler
        # Sıfır borçlu ve pozitif özkaynaklı şirketleri x4 = 1.0 ile cezalandırma;
        # güvenli borçsuz şirket üst sınırı (10.0) uygula.
        if total_liab > 0:
            x4 = eq / total_liab
            x4_zero_debt_cap = False
        elif eq > 0:
            x4 = 10.0
            x4_zero_debt_cap = True
        else:
            x4 = 0.0
            x4_zero_debt_cap = False

        # Altman Z'' Formülü (Standart Z'' sabit terimsiz; eşikler: Safe >= 2.60, Grey >= 1.10, Distress < 1.10)
        z_score = round(6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4, 2)

        # Bölge Tespiti
        if z_score >= 2.60:
            zone = "Safe"
            zone_tr = "GÜVENLİ BÖLGE"
            description = "İflas ve temerrüt riski son derece düşüktür. Güçlü bilanço tamponu."
            color = "emerald"
            gauge_pct = min(100, max(10, int((z_score / 5.0) * 100)))
        elif z_score >= 1.10:
            zone = "Grey"
            zone_tr = "GRİ BÖLGE (DİKKAT)"
            description = "Orta seviye finansal stres. Borçlanma ve likidite yakından izlenmeli."
            color = "amber"
            gauge_pct = min(100, max(10, int((z_score / 5.0) * 100)))
        else:
            zone = "Distress"
            zone_tr = "RİSKLİ / İFLAS BÖLGESİ"
            description = "Yüksek borçluluk ve yetersiz işletme sermayesi. Temerrüt riski mevcuttur."
            color = "rose"
            gauge_pct = max(10, int((max(0.0, z_score) / 5.0) * 100))

        return {
            "z_score": z_score,
            "formula": "Z'' = 6.56*X1 + 3.26*X2 + 6.72*X3 + 1.05*X4",
            "thresholds": {"safe": 2.60, "grey_low": 1.10},
            "zone": zone,
            "zone_tr": zone_tr,
            "description": description,
            "color": color,
            "gauge_pct": gauge_pct,
            "assumptions": {
                "x2_is_proxy": x2_is_proxy,
                "x2_source": x2_source,
                "x3_is_proxy": x3_is_proxy,
                "x3_source": x3_source,
                "x4_zero_debt_cap_applied": x4_zero_debt_cap,
            },
            "components": {
                "x1_net_working_capital": round(x1, 3),
                "x2_retained_earnings": round(x2, 3),
                "x3_ebit_to_assets": round(x3, 3),
                "x4_equity_to_liabilities": round(x4, 3),
            },
        }
