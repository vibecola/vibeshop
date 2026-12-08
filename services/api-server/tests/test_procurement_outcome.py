import pytest

from app.utils.procurement_outcome import offer_outcome


@pytest.mark.parametrize(
    ("request_status", "offer_status", "expected"),
    [
        ("closed", "accepted", "won"),
        ("closed", "sent", "lost"),
        ("closed", "rejected", "lost"),
        ("cancelled", "sent", "cancelled"),
        ("open", "rejected", None),
        ("open", "sent", None),
        ("open", None, None),
        ("cancelled", None, None),
    ],
)
def test_offer_outcome_table(request_status, offer_status, expected):
    assert offer_outcome(request_status, offer_status) == expected
