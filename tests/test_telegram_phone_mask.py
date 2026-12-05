from app.telegram_service import mask_phone


def test_mask_phone_shows_country_prefix_and_last_three_digits():
    assert mask_phone("+1 840 240 7819") == "+18***819"
    assert mask_phone("+1 228 262 9379") == "+12***379"
