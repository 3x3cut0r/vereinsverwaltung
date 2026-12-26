"""Check the rendered sandbox in Chrome against a disposable loopback stack."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Locator, Page, Route, WebSocketRoute

TIMEOUT_MS = 5_000
LAUNCH_TIMEOUT_MS = 30_000
VIEWPORT_WIDTHS = (390, 1440)
SAMPLES = {"demo-1": "Fußball", "demo-2": "Tischtennis", "demo-3": "Volleyball"}
DEV_BANNER = "DEV · Lokale Entwicklung · Nur Testdaten"
AUTH_REDIRECTS = {"/": "/overview/", "/logout/": "/"}
FOCUS_STYLE = """element => {
    const style = getComputedStyle(element);
    return [style.outlineStyle === 'none' ? '' : style.outline,
            style.boxShadow, style.borderColor, style.backgroundColor, style.color];
}"""


class SmokeFailure(Exception):
    """A check failed with a message that is safe to log."""


def origin_from_address(address: str) -> str:
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", address)
    if match is None or int(match[1]) > 65_535:
        raise ValueError("Expected a canonical 127.0.0.1:PORT address (port 1–65535).")
    # Chromium omits the default HTTP port when serializing URLs.
    return "http://127.0.0.1" if match[1] == "80" else f"http://{address}"


def load_page(page: Page, url: str, *, status: int = 200) -> None:
    response = page.goto(url, wait_until="load")
    if response is None or response.status != status or page.url != url:
        raise SmokeFailure(f"The expected sandbox page did not load with HTTP {status}.")


def check_login(page: Page) -> None:
    banner = page.locator("header")
    if not banner.is_visible() or " ".join(banner.inner_text().split()) != DEV_BANNER:
        raise SmokeFailure("The sandbox DEV banner is missing or incorrect.")
    username = page.locator("input#id_username[name=username][autofocus]")
    password = page.locator("input#id_password[name=password][type=password]")
    submit = page.get_by_role("button", name="Anmelden", exact=True)
    if not all(control.is_visible() for control in (username, password, submit)):
        raise SmokeFailure("The standard login controls are not visible.")
    if not username.evaluate("element => element === document.activeElement"):
        raise SmokeFailure("The username field did not receive autofocus.")
    if page.locator("main code").count():
        raise SmokeFailure("The login page exposes sample codes.")


def submit_with_response(page: Page, action: Callable[[], None], url: str, method: str) -> None:
    with page.expect_response(
        lambda response: (
            response.url == url
            and response.request.method == method
            and response.request.is_navigation_request()
        )
    ) as pending:
        action()
    if pending.value.status != 200:
        raise SmokeFailure(f"The expected sandbox {method} did not return HTTP 200.")


def fill_login(page: Page, password: str) -> None:
    page.locator("#id_username").fill("smoke")
    page.locator("#id_password").fill(password)


def check_overview(page: Page, origin: str, width: int) -> None:
    heading = page.locator("h1").filter(has_text=re.compile(r"^\s*Meine Rollen\s*$"))
    if not heading.is_visible():
        raise SmokeFailure("The role overview heading is missing.")
    check_layout(page, width)
    query = page.locator("input[name=q]")
    for term in ("xyz", "Admin"):
        url = f"{origin}/overview/?q={term}"
        query.fill(term)
        submit_with_response(page, lambda: query.press("Enter"), url, "GET")
        page.wait_for_url(url, wait_until="load")
        check_layout(page, width)
        if term == "xyz":
            empty = page.get_by_text(re.compile(r"^Keine Treffer\b"))
            role = page.get_by_role("link", name="Administration", exact=True)
            if not empty.is_visible() or role.is_visible():
                raise SmokeFailure("The unmatched role filter did not show an empty state.")

    role_path = "/roles/administrator/?q=Admin"
    role = page.get_by_role("link", name="Administration", exact=True)
    follow_link(page, role, origin, role_path)
    check_layout(page, width)
    page.go_back(wait_until="load")
    if page.url != f"{origin}/overview/?q=Admin" or query.input_value() != "Admin":
        raise SmokeFailure("Back navigation did not restore the role filter.")
    if not role.is_visible():
        raise SmokeFailure("Back navigation did not restore the filtered role result.")


def tab_to(page: Page, control: Locator, label: str) -> None:
    page.keyboard.press("Tab")
    if not control.is_visible() or not control.evaluate(
        "element => element.matches(':focus-visible')"
    ):
        raise SmokeFailure(f"Tab did not reach {label}.")


def check_link_target(link: Locator, path: str) -> None:
    if not link.is_visible() or link.get_attribute("href") != path:
        raise SmokeFailure("An expected sandbox link is missing or has the wrong target.")


def follow_link(
    page: Page, link: Locator, origin: str, path: str, *, tab_label: str | None = None
) -> None:
    check_link_target(link, path)
    url = f"{origin}{path}"
    if tab_label is not None:
        tab_to(page, link, tab_label)
        submit_with_response(page, lambda: page.keyboard.press("Enter"), url, "GET")
    else:
        submit_with_response(page, lambda: link.press("Enter"), url, "GET")
    page.wait_for_url(url, wait_until="load")


def check_foreign_role(page: Page, origin: str, width: int) -> None:
    load_page(page, f"{origin}/roles/board/", status=404)
    heading = page.locator("h1").filter(has_text=re.compile(r"^\s*Nicht gefunden\s*$"))
    if not heading.is_visible():
        raise SmokeFailure("The foreign role error heading 'Nicht gefunden' is missing.")
    check_layout(page, width)
    home = page.get_by_role("link", name="Zur Startseite", exact=True)
    follow_link(page, home, origin, "/overview/", tab_label="Zur Startseite")


def check_samples(page: Page) -> None:

    rows = page.locator("main li")
    remaining = SAMPLES.copy()
    if rows.count() != len(remaining):
        raise SmokeFailure("Expected exactly three synthetic samples.")
    for index in range(len(remaining)):
        row = rows.nth(index)
        code_element = row.locator("code")
        if not row.is_visible() or not code_element.is_visible():
            raise SmokeFailure("A synthetic sample row or code is not visible.")
        code = code_element.inner_text().strip()
        text = row.inner_text().strip()
        if not text.startswith(code) or text[len(code) :].strip() != remaining.pop(code, None):
            raise SmokeFailure("A synthetic sample code or label is incorrect.")


def check_layout(page: Page, width: int) -> None:
    fits: object = page.locator("html").evaluate(
        "html => Math.max(html.scrollWidth, document.body.scrollWidth) <= html.clientWidth"
    )
    if fits is not True:
        raise SmokeFailure(f"Horizontal overflow at {width} px.")


def check_page_layout(page: Page, url: str, heading: str, width: int) -> None:
    load_page(page, url)
    title = page.locator("h1").filter(has_text=re.compile(rf"^\s*{re.escape(heading)}\s*$"))
    if not title.is_visible():
        raise SmokeFailure(f"The sandbox heading '{heading}' is missing.")
    check_layout(page, width)


def check_invalid_registration(page: Page, url: str) -> None:
    page.locator("#id_email").fill("example@outside.invalid")
    submit = page.get_by_role("button", name="Code anfordern", exact=True)
    submit_with_response(page, lambda: submit.press("Enter"), url, "POST")
    page.wait_for_load_state("load")
    errors = page.locator(".errorlist")
    errors.wait_for(state="visible")
    if "@tsv-aschach.de" not in errors.inner_text():
        raise SmokeFailure("The registration error did not mention @tsv-aschach.de.")


def check_page(
    page: Page,
    origin: str,
    width: int,
    password: str,
    submit_auth: Callable[[Callable[[], None], str], None],
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    register_url = f"{origin}/register/"
    check_page_layout(page, register_url, "Registrierung", width)
    check_invalid_registration(page, register_url)
    url = f"{origin}/"
    load_page(page, url)
    check_login(page)
    check_layout(page, width)

    page.keyboard.insert_text("smoke")
    page.keyboard.press("Tab")
    if not page.locator("#id_password:focus").is_visible():
        raise SmokeFailure("Tab did not reach the password field.")
    page.keyboard.insert_text(f"{password}x")
    button = page.get_by_role("button", name="Anmelden", exact=True)
    unfocused_style: object = button.evaluate(FOCUS_STYLE)
    page.keyboard.press("Tab")
    if (
        not button.evaluate("element => element.matches(':focus-visible')")
        or button.evaluate(FOCUS_STYLE) == unfocused_style
    ):
        raise SmokeFailure("The keyboard focus on Anmelden is not visible.")
    register = page.get_by_role("link", name="Registrieren", exact=True)
    check_link_target(register, "/register/")
    tab_to(page, register, "Registrieren")
    page.keyboard.press("Shift+Tab")
    submit_with_response(page, lambda: page.keyboard.press("Enter"), url, "POST")
    page.wait_for_load_state("load")
    alert = page.get_by_role("alert")
    alert.wait_for(state="visible")
    if not alert.inner_text().strip():
        raise SmokeFailure("The failed login did not explain the error.")
    check_layout(page, width)

    fill_login(page, password)
    submit_auth(lambda: button.press("Enter"), "/")
    check_foreign_role(page, origin, width)
    for path, heading in (
        ("/accounts/", "Konten"),
        ("/accounts/new/", "Konto anlegen"),
        ("/rosters/", "Abteilungslisten"),
    ):
        check_page_layout(page, f"{origin}{path}", heading, width)
    load_page(page, f"{origin}/overview/")
    check_overview(page, origin, width)

    menu = page.locator("summary").filter(has_text=re.compile(r"^\s*Menü\s*$"))
    nav = page.get_by_role("navigation")
    samples = nav.get_by_role("link", name="Beispieldaten", exact=True)
    if width == 390:
        if not menu.is_visible() or samples.is_visible():
            raise SmokeFailure("The mobile navigation is not collapsed behind Menü.")
        menu.press("Enter")
        check_layout(page, width)
    elif page.locator("summary:visible").count():
        raise SmokeFailure("A collapsible menu is visible at desktop width.")
    follow_link(page, samples, origin, "/samples/")
    check_samples(page)
    check_layout(page, width)

    logout = page.get_by_role("button", name="Abmelden", exact=True)
    if width == 390:
        tab_to(page, menu, "Menü")
        page.keyboard.press("Enter")
        check_layout(page, width)
    tab_to(page, nav.get_by_role("link", name="Meine Rollen", exact=True), "Meine Rollen")
    tab_to(page, samples, "Beispieldaten")
    for label, path in (("Konten", "/accounts/"), ("Abteilungslisten", "/rosters/")):
        link = nav.get_by_role("link", name=label, exact=True)
        check_link_target(link, path)
        tab_to(page, link, label)
    tab_to(page, logout, "Abmelden")
    submit_auth(lambda: page.keyboard.press("Enter"), "/logout/")
    check_login(page)
    check_layout(page, width)


def check_context(
    context: BrowserContext, origin: str, password: str, browser_error: type[Exception]
) -> None:
    failure: str | None = None
    url = f"{origin}/"
    expected_post: str | None = None

    def handle_route(route: Route) -> None:
        nonlocal expected_post, failure
        try:
            if not route.request.url.startswith(url):
                failure = "Blocked a request outside the sandbox origin."
            elif failure is None:
                # Browser routing does not intercept subsequent hops of redirects.
                response = route.fetch(max_redirects=0, timeout=TIMEOUT_MS)
                try:
                    if not 300 <= response.status < 400:
                        route.fulfill(response=response)
                        return
                    if (
                        expected_post is not None
                        and route.request.url == f"{origin}{expected_post}"
                        and route.request.method == "POST"
                        and route.request.is_navigation_request()
                        and route.request.frame == page.main_frame
                        and response.status == 302
                        and response.headers.get("location") == AUTH_REDIRECTS[expected_post]
                    ):
                        expected_post = None
                        # The fetch applies cookies; never hand a redirect to Chromium.
                        route.fulfill(status=200, body="")
                        return
                    failure = "Blocked an unexpected sandbox redirect."
                finally:
                    response.dispose()
        except browser_error:
            failure = failure or "A sandbox request failed or timed out."
        with suppress(browser_error):
            route.abort()

    def block_websocket(socket: WebSocketRoute) -> None:
        nonlocal failure
        failure = "Blocked an unexpected WebSocket request."
        with suppress(browser_error):
            socket.close()

    context.set_default_timeout(TIMEOUT_MS)
    context.route("**/*", handle_route)
    context.route_web_socket("**/*", block_websocket)
    page = context.new_page()

    def submit_auth(action: Callable[[], None], path: str) -> None:
        nonlocal expected_post
        post_url = f"{origin}{path}"
        expected_post = path
        try:
            # The POST response can arrive before Chromium commits its navigation.
            with page.expect_event(
                "framenavigated",
                predicate=lambda frame: frame == page.main_frame and frame.url == post_url,
            ):
                submit_with_response(page, action, post_url, "POST")
                if expected_post is not None:
                    raise SmokeFailure("The expected authentication redirect did not occur.")
        finally:
            expected_post = None
        # A fresh browser navigation sends session cookies and passes through the same gate.
        load_page(page, f"{origin}{AUTH_REDIRECTS[path]}")

        if path == "/logout/":
            # The context request shares browser cookies without navigating the page.
            response = context.request.get(
                f"{origin}/overview/", max_redirects=0, timeout=TIMEOUT_MS
            )
            try:
                if (
                    response.status != 302
                    or response.headers.get("location") != "/?next=/overview/"
                ):
                    raise SmokeFailure("Protected overview did not redirect to login after logout.")
            finally:
                response.dispose()

    for width in VIEWPORT_WIDTHS:
        try:
            check_page(page, origin, width, password, submit_auth)
        finally:
            if failure is not None:
                raise SmokeFailure(failure)


def fail(message: str) -> int:
    print(f"Browser smoke failed: {message}", file=sys.stderr)
    return 1


def main(args: Sequence[str]) -> int:
    if len(args) != 1:
        return fail("Usage: browser_smoke.py 127.0.0.1:PORT (smoke password on stdin)")
    try:
        origin = origin_from_address(args[0])
    except ValueError as exc:
        return fail(str(exc))

    try:
        credential = sys.stdin.read(45) if not sys.stdin.isatty() else ""
    except OSError, UnicodeError:
        credential = ""
    if re.fullmatch(r"[A-Za-z0-9_-]{43}\n?", credential) is None:
        return fail("Expected a disposable smoke password on stdin.")
    password = credential.rstrip("\n")

    try:
        from playwright import sync_api
    except ImportError:
        return fail("Playwright is not available in the tools environment.")

    try:
        with sync_api.sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(
                    channel="chrome",
                    headless=True,
                    chromium_sandbox=True,
                    timeout=LAUNCH_TIMEOUT_MS,
                    args=[
                        # Send traffic outside the route handler only to a loopback sink.
                        "--proxy-server=http://127.0.0.1:1",
                        f"--proxy-bypass-list=<-loopback>;{args[0]}",
                        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    ],
                )
            except sync_api.TimeoutError:
                return fail("Chrome launch timed out.")
            except sync_api.Error:
                return fail("Could not launch Chrome. Check that Google Chrome is installed.")

            try:
                context = browser.new_context(service_workers="block", accept_downloads=False)
                try:
                    check_context(context, origin, password, sync_api.Error)
                finally:
                    context.close()
            finally:
                browser.close()
    except SmokeFailure as exc:
        return fail(str(exc))
    except sync_api.TimeoutError:
        return fail("The browser check timed out.")
    except sync_api.Error, OSError:
        return fail("Playwright could not complete the browser check.")
    except KeyboardInterrupt:
        return fail("Interrupted.")

    print("Browser smoke passed at 390 px and 1440 px.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
