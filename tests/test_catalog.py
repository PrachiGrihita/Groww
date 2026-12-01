"""Scheme/intent detection: typo, case, aliases, ambiguity."""

from app.catalog import (
    build_search_query,
    detect_intent,
    detect_scheme,
    normalize,
)


def test_normalise_typos():
    assert "expense ratio" in normalize("Expence Rato")
    assert "large cap" in normalize("HDFC LargeCap")
    assert "lock in" in normalize("lockin period")
    assert "elss" in normalize("tax saver fund")


def test_scheme_detection_exact():
    assert detect_scheme("HDFC Large Cap Fund").key == "hdfc-large-cap"
    assert detect_scheme("HDFC Flexi Cap").key == "hdfc-flexi-cap"
    assert detect_scheme("HDFC ELSS Tax Saver").key == "hdfc-elss"
    assert detect_scheme("HDFC Mid Cap Fund").key == "hdfc-mid-cap"


def test_scheme_detection_case_insensitive():
    assert detect_scheme("hdfc mid cap fund").key == "hdfc-mid-cap"
    assert detect_scheme("HDFC MIDCAP FUND").key == "hdfc-mid-cap"
    assert detect_scheme("HdFc FlExI cAp").key == "hdfc-flexi-cap"


def test_scheme_detection_typos():
    assert detect_scheme("hdfc larg cap fund").key == "hdfc-large-cap"
    assert detect_scheme("hdfc lareg cap").key == "hdfc-large-cap"
    assert detect_scheme("hdfc midcap").key == "hdfc-mid-cap"
    assert detect_scheme("hdfc taxsaver").key == "hdfc-elss"


def test_amc_detection():
    assert detect_scheme("HDFC Mutual Fund").key == "amc"
    assert detect_scheme("hdfc amc fund house").key == "amc"


def test_ambiguous_without_scheme():
    match = detect_scheme("What is the expense ratio?")
    assert match.key is None


def test_intents():
    assert detect_intent("Expense ratio of HDFC ELSS?").intent == "expense_ratio"
    assert detect_intent("Exit load?").intent == "exit_load"
    assert detect_intent("Minimum SIP?").intent == "min_sip"
    assert detect_intent("ELSS lock-in?").intent == "lock_in"
    assert detect_intent("Riskometer?").intent == "risk"
    assert detect_intent("Benchmark?").intent == "benchmark"
    assert detect_intent("Who manages this fund?").intent == "manager"
    assert detect_intent("How to download capital gains statement?").intent == "statement"
    assert detect_intent("What is the fund size?").intent == "aum"


def test_intent_typos():
    assert detect_intent("expence ratio").intent == "expense_ratio"
    assert detect_intent("exite load").intent == "exit_load"
    assert detect_intent("mangers of the fund").intent == "manager"


def test_search_query_enrichment():
    query = build_search_query("expense ratio", "hdfc-elss", "expense_ratio")
    assert "HDFC ELSS Tax Saver Fund Direct Plan Growth" in query
    assert "total expense ratio" in query
