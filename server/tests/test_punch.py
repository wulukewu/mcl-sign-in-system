"""Real Chromium against the mock site."""

import pytest

from app.projects import ProjectError, project_key, resolve_project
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
    assert len(site.submissions) == 1 and result.screenshot_saved and shot.stat().st_size > 0


async def test_check_submits_nothing(punch, site):
    result = await punch("check")
    assert result.status == "success" and result.projects == site.projects
    assert result.projects_loaded and result.resolved_project == site.projects[0]
    assert result.observed_state is None
    assert site.logins == 1 and site.opened_projects == site.submissions == []


async def test_contradictory_visible_buttons_cannot_authorize_a_signout(punch, site):
    site.extra_controls = "<button id=signout onclick=\"go('signout')\">簽退</button>"
    result = await punch("signout")
    assert result.status == "failed" and result.code == "no_button" and not result.retry
    assert result.observed_state is None and site.submissions == []


async def test_captcha_stops_before_login(punch, site):
    site.captcha = True
    result = await punch("signin")
    assert (result.code, result.retry, site.logins) == ("captcha", False, 0)
    assert not result.projects_loaded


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


def test_project_names_preserve_display_text_and_ignore_whitespace():
    name = "計畫：甲　乙"
    assert project_key(" 計畫：甲\n乙\t") == project_key(name) == "計畫：甲乙"
    assert resolve_project([" ", name], "auto", "") == name
    assert resolve_project([name, name + "延伸"], "exact", "計畫：甲乙") == name
    assert resolve_project([name, "其他"], "keyword", "甲 乙") == name
    assert resolve_project(["", name, "其他", "其他"], "first", "其他") == name


@pytest.mark.parametrize("mode", ["auto", "first", "exact", "keyword"])
def test_indistinguishable_projects_are_never_selected(mode):
    with pytest.raises(ProjectError) as error:
        resolve_project(["計畫甲", "計畫 甲"], mode, "計畫甲")
    assert error.value.code == "project_ambiguous"
    assert "計畫甲" not in error.value.message


@pytest.mark.parametrize("mode", ["keyword", "exact"])
def test_blank_search_does_not_implicitly_select_a_project(mode):
    with pytest.raises(ProjectError) as error:
        resolve_project(["唯一計畫"], mode, "　 ")
    assert error.value.code == "project_not_found"


@pytest.mark.parametrize(
    "action, mode, query, code",
    [
        ("check", "keyword", "甲", "project_ambiguous"),
        ("check", "exact", "甲", "project_not_found"),
        ("inspect", "auto", "", "project_ambiguous"),
        ("inspect", "exact", "計畫甲", "project_ambiguous"),
        ("signin", "first", "", "project_ambiguous"),
        ("signout", "keyword", "計畫甲", "project_ambiguous"),
    ],
)
async def test_unresolved_selection_returns_list_privately(punch, site, action, mode, query, code):
    site.projects = ["計畫甲", "計畫 甲", "計畫甲延伸", "其他單位"]
    result = await punch(action, project_mode=mode, project=query)
    assert (result.status, result.code, result.retry) == ("failed", code, False)
    assert result.projects_loaded and result.projects == site.projects
    assert result.resolved_project is None and result.observed_state is None
    assert all(name not in result.message for name in site.projects)
    assert site.opened_projects == site.submissions == []


async def test_only_actionable_named_rows_count(punch, site):
    site.extra_rows = """
        <tr><td>1</td><td>說明</td><td><a href="/">下載</a></td></tr>
        <tr><td>2</td><td>停用</td><td><a class="btn btn-default disabled">新增簽到</a></td></tr>
        <tr hidden><td>3</td><td>隱藏</td><td><a class="btn btn-default">新增簽到</a></td></tr>
    """
    site.projects = ["　 ", "可用計畫"]
    check = await punch("check", project_mode="auto")
    assert check.status == "success" and check.projects == ["可用計畫"]
    result = await punch("inspect", project_mode="first")
    assert result.status == "success" and result.resolved_project == check.resolved_project == "可用計畫"
    assert site.opened_projects == ["可用計畫"] and site.submissions == []

    site.projects = []
    empty = await punch("check", project_mode="auto")
    assert (empty.status, empty.code, empty.projects) == ("failed", "project_not_found", [])
    assert empty.projects_loaded


async def test_inspect_reads_only_the_selected_project_without_submitting(punch, site):
    site.projects = ["計畫：甲延伸", "計畫：甲"]
    other, target = site.projects
    assert (await punch("signin", project="計畫： 甲", project_mode="exact")).status == "success"
    signed_in = await punch("inspect", project=target, project_mode="exact")
    signed_out = await punch("inspect", project="延 伸")
    assert (signed_in.status, signed_in.observed_state, signed_in.resolved_project) == ("success", "in", target)
    assert (signed_out.status, signed_out.observed_state, signed_out.resolved_project) == ("success", "out", other)
    assert "已簽到" in signed_in.message and "未簽到" in signed_out.message
    assert site.opened_projects == [target, target, target, other]
    assert site.submissions == [("signin", target, "MCL工讀")]
    assert site.signed_in_projects == {target}
    assert (await punch("signout", project=target, project_mode="exact")).status == "success"
    assert site.submissions[-1] == ("signout", target, "") and not site.signed_in_projects


@pytest.mark.parametrize("mode, action", [("first", "signin"), ("auto", "signin"), ("keyword", "signout")])
async def test_verification_follows_the_original_full_name(punch, site, mode, action):
    target, other = "計畫甲", "計畫乙"
    site.projects = [target] if mode == "auto" else [target, other]
    site.projects_after_submit = [other, target + "延伸", target]
    if action == "signout":
        site.signed_in_projects.add(target)
    result = await punch(action, project=target, project_mode=mode)
    assert result.status == "success" and result.resolved_project == target
    assert result.projects_loaded and result.projects == site.projects
    assert result.observed_state == ("in" if action == "signin" else "out")
    assert site.opened_projects == [target, target]
    assert site.submissions == [(action, target, "MCL工讀" if action == "signin" else "")]


@pytest.mark.parametrize("readback", [["乙", "甲"], ["乙"], ["乙", "甲", "甲"], []])
async def test_verification_never_accepts_another_project_or_retries(punch, site, readback):
    site.projects = ["甲", "乙"]
    site.signed_in_projects.add("乙")  # Would falsely confirm a failed sign-in if we followed row 1.
    site.ignore_submit = True
    site.projects_after_submit = readback
    result = await punch("signin", project_mode="first")
    assert (result.status, result.code, result.retry) == ("failed", "unverified", False)
    assert result.projects_loaded and result.projects == readback and result.resolved_project == "甲"
    assert "乙" not in result.message
    assert site.opened_projects == (["甲", "甲"] if readback.count("甲") == 1 else ["甲"])
    assert site.submissions == [("signin", "甲", "MCL工讀")]


async def test_site_alert_and_timeout(punch, site):
    site.alert = "本日已超過可簽到時間"
    result = await punch("signin")
    assert result.code == "alert" and site.alert in result.message
    assert not result.projects_loaded
    site.alert, site.fail_lists = "", 1
    result = await punch("signin")
    assert (result.code, result.retry) == ("timeout", True)
    assert not result.projects_loaded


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
