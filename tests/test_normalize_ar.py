import pytest

from rafeeq.rag.normalize_ar import normalize_ar


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("أُرجِّع", "ارجع"),
        ("الشحـــن", "الشحن"),
        ("أحمد إرجاع آخر", "احمد ارجاع اخر"),
        ("مستشفى", "مستشفي"),
        ("١٤ يوم", "14 يوم"),
        ("۵۰۰ ریال", "500 ریال"),
        ("  الشحن \n\t مجاني  ", "الشحن مجاني"),
    ],
)
def test_each_rule(raw: str, expected: str) -> None:
    assert normalize_ar(raw) == expected


def test_arabic_and_western_digits_match() -> None:
    assert normalize_ar("خلال ١٤ يومًا") == normalize_ar("خلال 14 يومًا")


def test_english_is_unchanged() -> None:
    assert normalize_ar("Return Policy 14") == "Return Policy 14"


def test_running_twice_changes_nothing() -> None:
    once = normalize_ar("أُرجِّع الشحـــن ١٤ يومًا")
    assert normalize_ar(once) == once
