"""Unit tests for backend/parser.py CSV parsing and financial router ORM field mapping."""

from datetime import date, datetime
from backend.parser import parse_financials_csv, parse_turkish_number
from backend.routers.financials import _to_orm_fields


SAMPLE_CSV = """period,disclosure_date,donen_varliklar,duran_varliklar,toplam_varliklar,kisa_vadeli_yuk,uzun_vadeli_yuk,ozkaynaklar,net_satislar,favok,net_kar
2025/12,2026-03-02,436412000000,1560333000000,1996745000000,442076000000,643413000000,911256000000,955472000000,210500000000,118117000000
2024/12,2025-03-04,341910000000,1057696000000,1399606000000,339533000000,380061000000,680012000000,745430000000,165200000000,113357000000
"""


def test_parse_turkish_number_formats():
    assert parse_turkish_number("1.250.500,75") == 1250500.75
    assert parse_turkish_number("1,250,500.75") == 1250500.75
    assert parse_turkish_number("(42.500,50)") == -42500.50
    assert parse_turkish_number("₺120.000") == 120000.0
    assert parse_turkish_number("-") == 0.0
    assert parse_turkish_number(None) == 0.0


def test_parse_turkish_number_leading_dot_and_separator_symmetry():
    # Leading-separator decimals must never crash with ValueError
    assert parse_turkish_number(".500") == 0.5
    assert parse_turkish_number(",500") == 0.5
    assert parse_turkish_number("-.500") == -0.5
    assert parse_turkish_number("0.500") == 0.5
    assert parse_turkish_number("0,500") == 0.5
    # Symmetric thousands handling for 1..3 leading digits + 3 trailing digits
    assert parse_turkish_number("123,456") == 123456.0
    assert parse_turkish_number("123.456") == 123456.0
    assert parse_turkish_number("1.250") == 1250.0
    assert parse_turkish_number("1,250") == 1250.0
    # 4+ integer digits before single separator cannot be a thousands group -> decimal
    assert parse_turkish_number("1234.500") == 1234.5
    assert parse_turkish_number("1234,500") == 1234.5


def test_parse_financials_csv_standard():
    records, errors, warnings = parse_financials_csv(
        SAMPLE_CSV, default_ticker="THYAO", source_filename="THYAO_bilanco.csv"
    )
    assert len(errors) == 0
    assert len(records) == 2
    assert records[0]["ticker"] == "THYAO"
    assert records[0]["period"] == "2025/12"
    assert records[0]["toplam_varliklar"] == 1996745000000.0
    assert records[0]["ozkaynaklar"] == 911256000000.0
    assert records[0]["net_kar"] == 118117000000.0


def test_parse_financials_csv_semicolon_turkish_decimals():
    tr_csv = (
        "dönem;dönen_varlıklar;duran_varlıklar;kısa_vadeli_yük;uzun_vadeli_yük;özkaynaklar;hasılat;net_kâr\n"
        "2025/12;100.000.000,00;250.000.000,00;80.000.000,00;70.000.000,00;200.000.000,00;300.000.000,00;(15.000.000,00)\n"
    )
    records, errors, warnings = parse_financials_csv(
        tr_csv, default_ticker="TESTCO", source_filename="TESTCO.csv"
    )
    assert len(errors) == 0
    assert len(records) == 1
    st = records[0]
    assert st["donen_varliklar"] == 100_000_000.0
    assert st["duran_varliklar"] == 250_000_000.0
    assert st["toplam_varliklar"] == 350_000_000.0
    assert st["net_kar"] == -15_000_000.0


def test_to_orm_fields_maps_columns_and_dates():
    records, errors, _ = parse_financials_csv(
        SAMPLE_CSV, default_ticker="THYAO", source_filename="THYAO.csv"
    )
    assert not errors
    orm_dict = _to_orm_fields(records[0])
    assert orm_dict["ticker"] == "THYAO"
    assert orm_dict["period"] == "2025/12"
    assert isinstance(orm_dict["period_end_date"], date)
    assert isinstance(orm_dict["disclosure_date"], datetime)
    assert orm_dict["disclosure_date"].date() >= orm_dict["period_end_date"]
    assert orm_dict["donen_varliklar"] == 436412000000.0
    assert orm_dict["toplam_varliklar"] == 1996745000000.0
    assert orm_dict["ozkaynaklar"] == 911256000000.0
