"""Parser tests using real result PDFs saved in tests/fixtures/.

SK-68 and SK-70 have a 1st prize ticket in series "RS". An older parser
mistook "RS 685763" for a prize amount ("Rs :...") and dropped the ticket.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_result as fr  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
USUAL_TIERS = ["1st", "Cons", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th"]

CASES = [
    ("SK-68", "2026-09-04", "RS 685763"),
    ("SK-70", "2026-09-18", "RS 807384"),
]


@pytest.mark.parametrize("code, date, first_prize", CASES)
def test_rs_series_first_prize_is_kept(code, date, first_prize):
    row = {"draw_code": code, "draw_date": date, "uuid": "test", "lottery": "SUVARNA KERALAM"}
    result = fr.result_from_pdf(row, (FIXTURES / f"{code}.pdf").read_bytes())

    fr.check_result(row, result)  # the strict check must pass unchanged
    tiers = {t["tier"]: t for t in result["prizes"]}
    assert [t["tier"] for t in result["prizes"]] == USUAL_TIERS
    assert tiers["1st"]["tickets"] == [first_prize]
    assert tiers["1st"]["amount"] == 10000000
    assert len(tiers["Cons"]["tickets"]) == 11
    assert [len(tiers[t]["endings"]) for t in USUAL_TIERS[4:]] == [19, 6, 25, 76, 92, 144]


def test_rs_series_is_not_an_amount():
    line = "Cons Prize-Rs :5000/- RN 111111RS 222222 RT 333333"
    [tier] = fr.parse_prizes(line)
    assert tier["amount"] == 5000
    assert tier["tickets"] == ["RN 111111", "RS 222222", "RT 333333"]


# --- Consolation rule ---------------------------------------------------------

def _prizes(first, cons, others=()):
    return [
        {"tier": "1st", "tickets": [first], "endings": []},
        {"tier": "Cons", "tickets": list(cons), "endings": []},
        {"tier": "2nd", "tickets": list(others), "endings": []},
    ]


def test_consolation_rule_passes_on_real_pdfs():
    for code, date, _ in CASES:
        row = {"draw_code": code, "draw_date": date, "uuid": "test"}
        result = fr.result_from_pdf(row, (FIXTURES / f"{code}.pdf").read_bytes())
        fr.check_consolation(result["prizes"])


def test_consolation_rule_allows_bumper_sized_lists():
    fr.check_consolation(_prizes("JC 234427", ["JA 234427", "JB 234427", "JD 234427", "JE 234427"],
                                 ["JA 400634"]))


@pytest.mark.parametrize("prizes, problem", [
    (_prizes("RS 111111", ["RN 111111", "RO 222222"]), "not ending 111111"),
    (_prizes("RS 111111", ["RN 111111", "RS 111111"]), "1st prize series"),
    (_prizes("RS 111111", ["RN 111111", "RN 111111"]), "repeated"),
    (_prizes("RS 111111", ["RN 111111"], ["XX 999999"]), "not in this draw"),
    (_prizes("RS 111111", []), "No consolation"),
])
def test_consolation_rule_rejects(prizes, problem):
    with pytest.raises(fr.CheckFailed, match=problem):
        fr.check_consolation(prizes)
