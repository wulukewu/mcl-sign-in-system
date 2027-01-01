"""Exercise the built Vue panel against the real API and a local mock HumanSys."""

from playwright.sync_api import expect, sync_playwright

from .api_helpers import PASSWORD


def test_shared_device_invitation_and_old_tab_without_broadcast(panel):
    url, invite = panel
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 375, "height": 720})
        context.add_init_script("window.BroadcastChannel = undefined")
        old = context.new_page()
        assert context.request.post(f"{url}/api/register", data={
            "username": "library", "password": PASSWORD, "invite": invite,
        }).ok
        code = context.request.post(f"{url}/api/admin/invites", data={}).json()["code"]
        old.goto(f"{url}/#settings/notify")
        old.get_by_label("提前通知").fill("43")
        new = context.new_page()
        new.goto(f"{url}/?invite={code}")
        expect(new.get_by_role("main")).to_contain_text("library")
        new.get_by_role("button", name="登出並使用邀請").click()
        expect(new.get_by_label("邀請碼")).to_have_value(code)
        new.get_by_label("面板帳號").fill("physics")
        new.get_by_label("面板密碼").fill(PASSWORD)
        new.get_by_role("button", name="建立並登入").click()
        expect(new.get_by_role("heading", name="首次設定")).to_be_visible()
        with old.expect_response("**/api/settings") as stale:
            old.get_by_role("button", name="儲存通知偏好").click()
        assert stale.value.status == 401
        expect(old.get_by_role("heading", name="登入工讀打卡")).to_be_visible()
        current = context.request.get(f"{url}/api/me").json()
        assert current["username"] == "physics" and current["lead_minutes"] == 10
        browser.close()


def test_existing_account_can_load_choose_and_save_work_settings(panel, site):
    url, invite = panel
    site.projects = ["教學計畫"]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page_errors = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        # As on upgrade: saved credentials and a keyword, but no cached list yet.
        api = page.request
        assert api.post(f"{url}/api/register", data={
            "username": "member", "password": PASSWORD, "invite": invite,
        }).ok
        assert api.put(f"{url}/api/credentials", data={"mode": "cookies", "cookies": "remember=1"}).ok
        assert api.put(f"{url}/api/settings", data={"project_mode": "keyword", "project": "舊名稱"}).ok
        page.goto(f"{url}/#home")
        page.get_by_role("button", name="載入清單").click()
        pin = page.get_by_role("button", name="固定這個計畫")
        expect(pin).to_be_visible(timeout=30000)
        expect(page.get_by_text("Portal 已登入，請確認計畫")).to_be_visible()
        pin.click()
        expect(page.get_by_text("已儲存：固定「教學計畫」")).to_be_visible()

        site.projects.insert(0, "研究計畫")
        page.get_by_role("button", name="重整清單").click()
        expect(page.get_by_role("radio", name="教學計畫")).to_be_checked(timeout=30000)
        page.get_by_role("radio", name="研究計畫").check()
        page.get_by_label("工作內容", exact=True).fill("儀器維護")
        cap = page.get_by_label("每月時數上限")
        cap.fill("301")
        page.get_by_text("工作內容與每月上限", exact=True).click()
        expect(cap).to_be_hidden()
        page.get_by_role("button", name="儲存打卡設定").click()
        expect(cap).to_be_focused()
        cap.fill("42")
        page.get_by_role("button", name="儲存打卡設定").click()
        expect(page.get_by_text("已儲存：固定「研究計畫」")).to_be_visible()
        page.reload()
        expect(page.get_by_role("radio", name="研究計畫")).to_be_checked()
        expect(page.get_by_label("工作內容", exact=True)).to_have_value("儀器維護")
        expect(page.get_by_label("每月時數上限")).to_have_value("42")
        assert not site.opened_projects and not site.submissions
        assert not page_errors
        browser.close()


def test_finish_setup_saves_preferences_before_leaving(panel):
    url, invite = panel
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 375, "height": 740})
        api = page.request
        assert api.post(f"{url}/api/register", data={
            "username": "assistant", "password": PASSWORD, "invite": invite,
        }).ok
        assert api.put(f"{url}/api/credentials", data={"mode": "cookies", "cookies": "remember=1"}).ok
        assert api.post(f"{url}/api/shifts", data={"weekday": 1, "start": "09:00", "end": "11:00"}).ok
        page.goto(f"{url}/#setup/notify")
        lead = page.get_by_label("提前通知")
        lead.fill("35")
        page.get_by_label("打卡成功也通知我").uncheck()
        finish = page.get_by_role("button", name="儲存偏好並完成設定")
        hook = page.get_by_label("Webhook 網址")
        hook.fill("unfinished")
        finish.click()
        expect(hook).to_be_focused()
        hook.clear()

        assert api.put(f"{url}/api/settings", data={"lead_minutes": 15}).ok
        with page.expect_response("**/api/settings") as conflict:
            finish.click()
        assert conflict.value.status == 409
        expect(lead).to_have_value("35")
        page.reload()
        expect(lead).to_have_value("15")
        lead.fill("35")
        page.get_by_label("打卡成功也通知我").uncheck()
        finish.press("Enter")
        expect(page.get_by_role("heading", name="今日總覽")).to_be_visible()
        saved = api.get(f"{url}/api/me").json()
        assert saved["lead_minutes"] == 35 and not saved["notify_success"]
        assert not saved["has_webhook"]
        browser.close()


def test_member_filter_reflows_and_reaches_last_status_on_a_small_screen(panel):
    url, invite = panel
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 568}, has_touch=True, is_mobile=True)
        assert page.request.post(f"{url}/api/register", data={
            "username": "library", "password": PASSWORD, "invite": invite,
        }).ok
        page.goto(f"{url}/#admin")
        search = page.get_by_role("searchbox", name="搜尋成員帳號")
        status = page.get_by_label("篩選成員狀態")
        expect(status).to_be_visible()
        page.evaluate("document.documentElement.style.fontSize = '24px'")
        search.fill("libr")
        field = search.bounding_box()
        assert field["y"] + field["height"] <= status.bounding_box()["y"]
        status.evaluate("s => s.scrollIntoView({block: 'center'})")
        status.tap()
        page.keyboard.press("End")
        last = status.locator('option[value="disabled"]')
        expect(last).to_be_in_viewport(ratio=1)
        box = last.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(status).to_have_value("disabled")
        expect(page.get_by_role("heading", name="成員 0 / 1 人")).to_be_visible()
        page.get_by_role("button", name="顯示全部成員").tap()
        expect(search).to_be_focused()
        expect(search).to_have_value("")
        expect(status).to_have_value("all")
        expect(page.get_by_role("heading", name="成員 1 人")).to_be_visible()
        expect(page.get_by_text("自己", exact=True)).to_be_visible()
        browser.close()


def test_shift_hours_and_clock_edits_save_the_same_minutes(panel):
    url, invite = panel
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 720})
        assert page.request.post(f"{url}/api/register", data={
            "username": "worker", "password": PASSWORD, "invite": invite,
        }).ok
        page.goto(f"{url}/#home")
        page.get_by_role("link", name="排班", exact=True).click()

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        dialog = page.get_by_role("dialog")
        start = dialog.get_by_label("簽到時間", exact=True)
        end = dialog.get_by_label("簽退時間", exact=True)
        hours = dialog.get_by_label("每班時數")
        button("新增班次").click()
        button("週一").click()
        button("週三").click()
        button("5 小時").click()
        expect(hours).to_have_value("5")
        hours.fill("3.5")
        expect(end).to_have_value("12:30")
        page.go_back()
        expect(page.get_by_role("button", name="放棄並離開")).to_be_visible()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(1)
        expect(hours).to_have_value("3.5")
        expect(page).to_have_url(f"{url}/#schedule")
        start.fill("09:15")
        expect(end).to_have_value("12:45")
        expect(dialog.get_by_text("09:15–12:45", exact=True)).to_be_visible()
        button("加入排班").click()
        expect(dialog).to_have_count(0)
        page.reload()
        expect(page.get_by_text("09:15–12:45", exact=True)).to_have_count(2)
        expect(page.get_by_text("2 班 · 7 小時", exact=True)).to_be_visible()

        button("整批調整").click()
        button("統一時間").click()
        expect(hours).to_have_value("3.5")
        hours.clear()
        expect(button("套用至 2 班")).to_be_disabled()
        start.fill("20:30")
        hours.fill("3.5")
        expect(dialog.get_by_role("alert")).to_contain_text("不能跨日")
        expect(button("套用至 2 班")).to_be_disabled()
        hours.fill("1.25")
        expect(end).to_have_value("21:45")
        end.fill("21:50")
        expect(hours).to_have_value("1.33")
        button("套用至 2 班").click()
        expect(dialog).to_have_count(0)
        page.reload()
        expect(page.get_by_text("20:30–21:50", exact=True)).to_have_count(2)
        expect(page.get_by_text("2 班 · 2 小時 40 分", exact=True)).to_be_visible()
        browser.close()
