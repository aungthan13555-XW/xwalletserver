from app.telegram_service import normalize_telegram_phone


def test_normalizes_international_phone_numbers_without_country_assumptions():
    assert normalize_telegram_phone('+95 9 123 456 789') == '+959123456789'
    assert normalize_telegram_phone('+1 (212) 555-0100') == '+12125550100'
    assert normalize_telegram_phone('+86-138-0013-8000') == '+8613800138000'


def test_rejects_missing_country_prefix_and_bad_lengths():
    import pytest
    with pytest.raises(ValueError):
        normalize_telegram_phone('2125550100')
    with pytest.raises(ValueError):
        normalize_telegram_phone('+1234567')
    with pytest.raises(ValueError):
        normalize_telegram_phone('+1234567890123456')


def test_rejects_multiple_or_misplaced_plus_signs():
    import pytest
    with pytest.raises(ValueError):
        normalize_telegram_phone('++12125550100')
    with pytest.raises(ValueError):
        normalize_telegram_phone('1+2125550100')
