"""A stand-in for NCU Portal and HumanSys.

Built from the selectors main.py and PR #34 use, plus the public Portal login form.
It is NOT a copy of the real HumanSys pages, so passing here does not prove the real site works.
Run it alone with: python -m tests.mock_site
"""

from dataclasses import dataclass, field
from html import escape

import pyotp
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

ACCOUNT, PASSWORD, OTP = "110201000", "portal-password", "JBSWY3DPEHPK3PXP"


@dataclass
class State:
    signed_in_projects: set[str] = field(default_factory=set)
    opened_projects: list[str] = field(default_factory=list)
    submissions: list = field(default_factory=list)
    logins: int = 0
    captcha: bool = False
    otp: bool = False
    alert: str = ""
    ignore_submit: bool = False  # the button "works" but nothing is recorded
    fail_lists: int = 0  # respond slowly this many times
    projects: list[str] = field(default_factory=lambda: ["計畫：數學系教學創新精進計畫", "計畫：其他單位"])
    projects_after_submit: list[str] | None = None
    extra_rows: str = ""
    extra_controls: str = ""
    remember: int = 1

    @property
    def signed_in(self) -> bool:
        """Shortcut for the first project in single-project tests."""
        return bool(self.projects) and self.projects[0] in self.signed_in_projects

    @signed_in.setter
    def signed_in(self, value: bool) -> None:
        if value:
            self.signed_in_projects.add(self.projects[0])
        else:
            self.signed_in_projects.discard(self.projects[0])


def page(body: str) -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>mock</title><body>{body}</body>")


def create_mock(state: State) -> FastAPI:
    app = FastAPI()

    def session(request: Request) -> bool:
        return request.cookies.get("session") == "ok"

    def enter() -> RedirectResponse:
        response = RedirectResponse("/", 303)
        response.set_cookie("session", "ok")
        return response

    @app.get("/login")
    def login(request: Request):
        if session(request):
            return RedirectResponse("/")
        if request.cookies.get("remember") == str(state.remember):
            return page("<form method=post action=/remembered><button id=submit>Login</button></form>")
        captcha = "<div class=g-recaptcha>captcha</div>" if state.captcha else ""
        return page(
            "<form method=post action=/login><input id=inputAccount name=username>"
            f"<input id=inputPassword name=password type=password>{captcha}"
            "<button type=submit class='btn btn-primary'>Login to Portal</button></form>"
        )

    @app.post("/login")
    def submit(username: str = Form(""), password: str = Form("")):
        state.logins += 1
        if (username, password) != (ACCOUNT, PASSWORD):
            return RedirectResponse("/login", 303)
        return RedirectResponse("/totp", 303) if state.otp else enter()

    @app.get("/totp")
    def totp():
        return page("<form method=post action=/totp><input id=totp-code name=code></form>")

    @app.post("/totp")
    def totp_submit(code: str = Form("")):
        return enter() if pyotp.TOTP(OTP).verify(code) else RedirectResponse("/totp", 303)

    @app.post("/remembered")
    def remembered():
        state.remember += 1  # rotates, like a real remember-me cookie may
        response = enter()
        response.set_cookie("remember", str(state.remember))
        return response

    @app.get("/")
    def home():
        return page("<a id=tab-home>Home</a>")

    @app.get("/HumanSys/oauthLogin")
    def oauth(request: Request):
        return RedirectResponse("/consent" if session(request) else "/login")

    @app.get("/consent")
    def consent():
        return page("<form method=post action=/HumanSys/granted><button class='btn btn-primary'>同意</button></form>")

    @app.post("/HumanSys/granted")
    def granted():
        response = RedirectResponse("/HumanSys/student", 303)
        response.set_cookie("humansys", "ok")
        return response

    @app.get("/HumanSys/student")
    def student():
        return page("HumanSys")

    @app.get("/HumanSys/student/stdSignIn")
    async def listing(request: Request):
        if request.cookies.get("humansys") != "ok":
            return RedirectResponse("/login")
        if state.fail_lists:
            import asyncio

            state.fail_lists -= 1
            await asyncio.sleep(4)
        if state.alert:
            return page(f"<form id=form1><div>{state.alert}</div></form>")
        rows = state.extra_rows
        for i, name in enumerate(state.projects):
            path = f"/HumanSys/student/add/{i}"
            # Exercise the legacy class selector and the text-only link without an href.
            if i % 2:
                link = f"""<a onclick="location.href='{path}'">新增簽到</a>"""
            else:
                link = f"<a class='btn btn-default' href='{path}'>打卡</a>"
            rows += f"<tr><td>{i}</td><td>{escape(name)}</td><td>{link}</td></tr>"
        return page(f"<table><tr><th>#</th><th>計畫</th><th></th></tr>{rows}</table>")

    @app.get("/HumanSys/student/add/{index}")
    def add(index: int):
        project = state.projects[index]
        state.opened_projects.append(project)
        # Simulate a preceding project's inactive modal, including duplicate control IDs.
        inactive = ""
        if index:
            inactive = (
                "<div hidden><textarea id=AttendWork></textarea>"
                "<button id=signin>簽到</button><button id=signout>簽退</button></div>"
            )
        if project in state.signed_in_projects:
            button = "<button type=button id=signout onclick=\"go('signout')\">簽退</button>"
        else:
            button = "<button type=button id=signin onclick=\"go('signin')\">簽到</button>"
        return page(
            f"{inactive}<main><textarea id=AttendWork></textarea>{button}{state.extra_controls}</main><script>"
            "async function go(a){if(!confirm('確定？'))return;"
            "const f=new FormData();f.set('action',a);f.set('work',document.querySelector('main #AttendWork').value);"
            f"f.set('project','{index}');"
            "await fetch('/HumanSys/student/save',{method:'POST',body:f})}</script>"
        )

    @app.post("/HumanSys/student/save")
    async def save(action: str = Form(), work: str = Form(""), project: str = Form()):
        import asyncio

        await asyncio.sleep(0.3)
        name = state.projects[int(project)]
        state.submissions.append((action, name, work))
        if not state.ignore_submit:
            if action == "signin":
                state.signed_in_projects.add(name)
            else:
                state.signed_in_projects.discard(name)
        if state.projects_after_submit is not None:
            state.projects, state.projects_after_submit = state.projects_after_submit, None
        return {"ok": True}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_mock(State()), host="0.0.0.0", port=9000)
