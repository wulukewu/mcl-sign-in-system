"""Real Chromium against the mock site."""

import pytest

from app.punch import Puncher, otp_secret, parse_cookies

from .mock_site import ACCOUNT, OTP, PASSWORD

CREDS = {"mode": "password", "account": ACCOUNT, "password": PASSWORD, "otp": ""}


@pytest.fixture
def punch(config, site):
    async def go(action, creds=CREDS, project="計畫：數學系", **kwargs):
        return await Puncher(config).run(action, creds, project, "MCL工讀", **kwargs)

    return go


async def test_sign_in_then_out(punch, site):
    assert (await punch("signin")).status == "success"
    assert site.submissions == [("signin", "計畫：數學系教學創新精進計畫", "MCL工讀")]
    assert (await punch("signout")).status == "success"
    assert not site.signed_in


async def test_repeating_never_toggles(punch, site):
    site.signed_in = True
    assert (await punch("signin")).status == "already"
    site.signed_in = False
    result = await punch("signout")
    assert (result.status, result.code) == ("failed", "not_signed_in")
    assert site.submissions == []


async def test_silent_rejection_is_not_success(punch, site, tmp_path):
    site.ignore_submit = True
    shot = tmp_path / "shot.png"
    result = await punch("signin", screenshot=shot)
    assert (result.status, result.code, result.retry) == ("failed", "unverified", False)
    assert "確定？" in result.message
    assert len(site.submissions) == 1 and shot.stat().st_size > 0


async def test_check_submits_nothing(punch, site):
    result = await punch("check")
    assert result.status == "success" and result.projects == site.projects
    assert site.submissions == []


async def test_captcha_stops_before_login(punch, site):
    site.captcha = True
    result = await punch("signin")
    assert (result.code, result.retry, site.logins) == ("captcha", False, 0)


async def test_wrong_password_is_never_retried(punch, site):
    result = await punch("signin", {**CREDS, "password": "nope"})
    assert (result.code, result.retry, result.credentials) == ("bad_credentials", False, True)


async def test_otp(punch, site):
    site.otp = True
    assert (await punch("check")).code == "otp_required"
    assert (await punch("check", {**CREDS, "otp": "GEZDGNBVGY3TQOJQ"})).code == "otp_rejected"
    assert (await punch("check", {**CREDS, "otp": OTP})).status == "success"


async def test_cookies_are_refreshed(punch, site):
    result = await punch("check", {"mode": "cookies", "cookies": "remember=1"})
    assert result.status == "success" and parse_cookies(result.cookies)["remember"] == "2"
    stale = await punch("check", {"mode": "cookies", "cookies": "remember=1"})
    assert (stale.code, stale.credentials) == ("cookie_expired", True)


async def test_project_must_match_exactly_one(punch, site):
    assert (await punch("signin", project="計畫：不存在")).code == "project_not_found"
    assert (await punch("signin", project="計畫")).code == "project_ambiguous"
    assert site.submissions == []


async def test_site_alert_and_timeout(punch, site):
    site.alert = "本日已超過可簽到時間"
    result = await punch("signin")
    assert result.code == "alert" and site.alert in result.message
    site.alert, site.fail_lists = "", 1
    result = await punch("signin")
    assert (result.code, result.retry) == ("timeout", True)


async def test_dead_proxy_does_not_fall_back(punch, site, config):
    config.browser_proxy = "socks5://127.0.0.1:1"
    # Chromium skips the proxy for loopback, so aim at a public name.
    config.portal_base = "http://portal.example"
    result = await punch("signin")
    assert (result.code, result.retry, site.logins) == ("network", True, 0)


def test_input_parsing():
    assert parse_cookies("Cookie: a=1; b=x=y;") == {"a": "1", "b": "x=y"}
    assert otp_secret(f"otpauth://totp/NCU:me?secret={OTP}&issuer=NCU") == OTP
    for bad in ("", "otpauth://totp/x", "not base32!"):
        with pytest.raises(ValueError):
            otp_secret(bad)
