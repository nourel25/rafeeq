import pytest

from rafeeq.agent.confirmation import read_confirmation


@pytest.mark.parametrize(
    "text", ["أيوه", "ايوة!", "نعم، أؤكد", "أيوه موافق", "Yes", "أكّد.", "yes confirm"]
)
def test_clear_yes(text: str) -> None:
    assert read_confirmation(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "لا",
        "لأ",
        "إلغاء",
        "No thanks",
        "مش موافق",
        "عايز ألغي التأكيد",
        "الغي تأكيد الاسترداد",
        "خلاص، مش عايز",
        "لا ما أبغى",
        "cancel it",
    ],
)
def test_clear_no(text: str) -> None:
    assert read_confirmation(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "ممكن",
        "شوف إنت",
        "يمكن",
        "ok maybe",
        "أيوه بس غيّر العنوان الأول",
        "هو أنا لو قلت أيوه هيحصل إيه؟",
        "yes?? why so much",
        "👍",
        "",
    ],
)
def test_anything_else_is_not_an_answer(text: str) -> None:
    assert read_confirmation(text) is None
