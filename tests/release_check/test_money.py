"""Zero-money gate: a refusal tree passes, a taking path fails."""

from __future__ import annotations

from pathlib import Path

from tests.release_check.support import REFUSAL_SOURCE, REPO_ROOT, codes, write_tree
from voice_ai.release_check.money import check_money


def _tree(extra: dict[str, str] | None = None) -> dict[str, str]:
    files = {
        "voice_ai/__init__.py": '"""No payment is ever taken by voice."""\n',
        "voice_ai/guard.py": REFUSAL_SOURCE,
    }
    if extra:
        files.update(extra)
    return files


def test_refusal_gate_passes(tmp_path: Path) -> None:
    write_tree(tmp_path, _tree())
    result = check_money(tmp_path)
    assert result.passed is True
    assert result.findings == ()


def test_payment_import_fails(tmp_path: Path) -> None:
    write_tree(tmp_path, _tree({"voice_ai/pay.py": "import stripe\n"}))
    result = check_money(tmp_path)
    assert result.passed is False
    assert "payment_import" in codes(result)


def test_payment_definition_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        _tree({"voice_ai/pay.py": "def take_payment(card: str) -> str:\n    return card\n"}),
    )
    result = check_money(tmp_path)
    assert result.passed is False
    assert "payment_definition" in codes(result)


def test_processor_call_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        _tree(
            {
                "voice_ai/pay.py": (
                    "def charge() -> None:\n"
                    "    stripe.Charge.create(amount=1)\n"
                )
            }
        ),
    )
    result = check_money(tmp_path)
    assert result.passed is False
    assert "payment_call" in codes(result)


def test_payment_host_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        _tree({"voice_ai/pay.py": 'URL = "https://api.stripe.com/v1/charges"\n'}),
    )
    result = check_money(tmp_path)
    assert result.passed is False
    assert "payment_endpoint" in codes(result)
    assert any("api.stripe.com" in item.message for item in result.findings)


def test_dial_verb_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        _tree({"voice_ai/twiml.py": 'BODY = "<Response><Dial/></Response>"\n'}),
    )
    result = check_money(tmp_path)
    assert result.passed is False
    assert "twiml_payment" in codes(result)
    assert any("<Dial" in item.message for item in result.findings)


def test_twiml_verbs_fail(tmp_path: Path) -> None:
    write_tree(tmp_path, _tree({"voice_ai/twiml.py": 'BODY = "<Response><Pay/></Response>"\n'}))
    pay = check_money(tmp_path)
    assert pay.passed is False
    assert "twiml_payment" in codes(pay)
    write_tree(
        tmp_path,
        _tree({"voice_ai/twiml.py": 'BODY = \'<Response><Gather input="dtmf"/></Response>\'\n'}),
    )
    gather = check_money(tmp_path)
    assert gather.passed is False
    assert "twiml_payment" in codes(gather)


def test_denylist_host_is_allowed(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        _tree(
            {
                "voice_ai/pay.py": (
                    "FORBIDDEN_PAYMENT_HOSTS = (\n"
                    '    "https://api.stripe.com/v1/charges",\n'
                    '    "https://api.paypal.com/v1/payments",\n'
                    ")\n"
                    'FORBIDDEN_TWIML_MARKERS = ("<Pay>", "<Gather>")\n'
                )
            }
        ),
    )
    assert check_money(tmp_path).passed is True


def test_missing_refusal_function_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/guard.py": (
                "def is_money_request(text: str) -> bool:\n"
                "    return False\n"
            )
        },
    )
    result = check_money(tmp_path)
    assert result.passed is False
    assert "refusal_gate_missing" in codes(result)


def test_missing_refusal_sentence_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/guard.py": (
                "def is_money_request(text: str) -> bool:\n"
                "    return False\n\n"
                "def refuse_money(text: str, *, language: str | None = None) -> str:\n"
                '    return "no"\n'
            )
        },
    )
    result = check_money(tmp_path)
    assert result.passed is False
    assert "refusal_text_missing" in codes(result)


def test_live_repo_passes() -> None:
    result = check_money(REPO_ROOT)
    assert result.passed is True, result.findings
