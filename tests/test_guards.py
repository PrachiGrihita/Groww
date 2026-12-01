"""Guard tests: PII, advice, performance, scope, greetings."""

from app.stages.guards import (
    detect_pii,
    is_advice,
    is_greeting,
    is_out_of_scope,
    is_performance_question,
    run_guards,
)


def test_detects_pan():
    assert detect_pii("My PAN is ABCDE1234F") == "PAN"


def test_detects_email_phone_aadhaar():
    assert detect_pii("mail me at user@example.com") == "email"
    assert detect_pii("call 9876543210") == "phone number"
    assert detect_pii("aadhaar 1234 5678 9012") == "Aadhaar"


def test_does_not_flag_facts():
    assert detect_pii("What is the expense ratio of HDFC Large Cap Fund?") is None
    assert detect_pii("ELSS lock-in is 3 years") is None


def test_advice_questions_blocked():
    assert is_advice("Should I buy HDFC Mid Cap Fund?")
    assert is_advice("Which is the best fund in HDFC?")
    assert is_advice("Is this a good investment?")
    assert is_advice("Build me a portfolio of HDFC funds")


def test_factual_questions_not_blocked():
    assert not is_advice("What is the exit load of HDFC Flexi Cap?")
    assert not is_advice("Minimum SIP for HDFC Mid Cap?")
    assert not is_advice("How do I download my capital gains statement?")


def test_performance_detection():
    assert is_performance_question("What returns did HDFC Large Cap give?")
    assert is_performance_question("Compare returns of HDFC Mid Cap and Large Cap")
    assert not is_performance_question("How do I download my capital gains statement?")


def test_scope_and_greeting():
    assert is_greeting("hello")
    assert is_greeting("What can you do?")
    assert not is_greeting("Expense ratio of HDFC ELSS?")
    assert is_out_of_scope("What is the weather in Mumbai?")


def test_run_guards_order_and_no_pii_echo():
    result = run_guards("My PAN is ABCDE1234F, expense ratio?")
    assert result.blocked
    assert result.guard_type == "pii"
    assert "ABCDE1234F" not in result.message
    assert result.source_url.startswith("https://groww.in/")


def test_advice_refusal_has_link():
    result = run_guards("Should I sell HDFC ELSS?")
    assert result.blocked
    assert result.guard_type == "advice"
    assert result.source_url.startswith("https://groww.in/")
