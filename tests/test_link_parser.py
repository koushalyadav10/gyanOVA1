"""
Unit tests for TelegramLinkParser.
Verifies parsing of Web Telegram URLs, t.me/c links, public usernames, and numeric IDs.
"""

from core.channel_scanner import TelegramLinkParser


def test_telegram_web_a_link():
    url = "https://web.telegram.org/a/#-1004454195218_521"
    parsed = TelegramLinkParser.parse(url)
    assert parsed["is_valid"] is True
    assert parsed["channel_id"] == -1004454195218
    assert parsed["message_id"] == 521


def test_telegram_web_k_link():
    url = "https://web.telegram.org/k/#-1001234567890_99"
    parsed = TelegramLinkParser.parse(url)
    assert parsed["is_valid"] is True
    assert parsed["channel_id"] == -1001234567890
    assert parsed["message_id"] == 99


def test_tme_c_private_link():
    url = "https://t.me/c/4454195218/521"
    parsed = TelegramLinkParser.parse(url)
    assert parsed["is_valid"] is True
    assert parsed["channel_id"] == -1004454195218
    assert parsed["message_id"] == 521


def test_tme_public_channel_link():
    url = "https://t.me/maths_academy/150"
    parsed = TelegramLinkParser.parse(url)
    assert parsed["is_valid"] is True
    assert parsed["username"] == "maths_academy"
    assert parsed["message_id"] == 150


def test_tme_channel_without_message_id():
    url = "https://t.me/reasoning_classes"
    parsed = TelegramLinkParser.parse(url)
    assert parsed["is_valid"] is True
    assert parsed["username"] == "reasoning_classes"
    assert parsed["message_id"] is None


def test_raw_numeric_id():
    parsed1 = TelegramLinkParser.parse("-1004454195218")
    assert parsed1["is_valid"] is True
    assert parsed1["channel_id"] == -1004454195218

    # Positive ID should get -100 prefix added for channel peer standard
    parsed2 = TelegramLinkParser.parse("4454195218")
    assert parsed2["is_valid"] is True
    assert parsed2["channel_id"] == -1004454195218


def test_private_invite_link():
    url = "https://t.me/+ykQtAaUbaeI2MjU9"
    parsed = TelegramLinkParser.parse(url)
    assert parsed["is_valid"] is True
    assert parsed["invite_hash"] == "ykQtAaUbaeI2MjU9"


def test_invalid_input():
    parsed = TelegramLinkParser.parse("not_a_valid_telegram_link")
    assert parsed["is_valid"] is False
