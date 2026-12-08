import pytest

from app.clients.smtp import _build_message


@pytest.mark.parametrize("separator", ["\n", "\r", "\r\n"])
def test_multiline_subject_is_safe_without_changing_body(separator):
    body = f"Мебель{separator}Освещение"
    message = _build_message(
        to="company@example.com",
        subject=f"Дизайнер ищет: {body}",
        html="<p>Мебель</p>",
        text="Мебель\nОсвещение",
    )

    assert str(message["Subject"]) == "Дизайнер ищет: Мебель Освещение"
    assert message.get_body(preferencelist=("plain",)).get_content() == "Мебель\nОсвещение\n"
    assert message["Message-ID"]
    message.as_bytes()
