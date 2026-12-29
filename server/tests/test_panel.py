"""Exercise the built Vue panel against the real API and a local mock HumanSys."""

from playwright.sync_api import expect, sync_playwright

from .api_helpers import PASSWORD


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
        page.get_by_label("每月時數上限").fill("42")
        page.get_by_role("button", name="儲存打卡設定").click()
        expect(page.get_by_text("已儲存：固定「研究計畫」")).to_be_visible()
        page.reload()
        expect(page.get_by_role("radio", name="研究計畫")).to_be_checked()
        expect(page.get_by_label("工作內容", exact=True)).to_have_value("儀器維護")
        expect(page.get_by_label("每月時數上限")).to_have_value("42")
        assert not site.opened_projects and not site.submissions
        assert not page_errors
        browser.close()
