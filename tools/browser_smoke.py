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
REGISTRATION_PATH = "/register/"
REGISTRATION_DOMAIN = "music.example"
AUTH_REDIRECTS = {"/": "/overview/", "/logout/": "/"}
MEMBERS_PATH = "/members/"
MEMBER_SUBPATH = re.compile(r"/members/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+/?")
MEMBER_DETAIL_TARGET = re.compile(r"/members/[1-9][0-9]*/")
MEMBER_SEARCH_TARGET = re.compile(
    r"/members/\?(?:date=\d{4}-\d{2}-\d{2}&)?(?:sort=number&)?search=[A-Za-z0-9_-]{43}"
)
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


def tab_to(page: Page, control: Locator, label: str, *, skip: Locator | None = None) -> None:
    page.keyboard.press("Tab")
    if skip is not None and skip.evaluate("element => element === document.activeElement"):
        page.keyboard.press("Tab")
    if not control.is_visible() or not control.evaluate(
        "element => element.matches(':focus-visible')"
    ):
        raise SmokeFailure(f"Tab did not reach {label}.")


def reach_by_keyboard(page: Page, control: Locator, label: str) -> None:
    if not control.is_visible():
        raise SmokeFailure(f"{label} is not visible to the smoke user.")
    focused = "element => element === document.activeElement"
    baseline = None if control.evaluate(focused) else control.evaluate(FOCUS_STYLE)
    for _ in range(40):
        page.keyboard.press("Tab")
        if control.evaluate(focused):
            if control.evaluate("element => element.matches(':focus-visible')") and (
                baseline is None or control.evaluate(FOCUS_STYLE) != baseline
            ):
                return
            raise SmokeFailure(f"The keyboard focus on {label} is not visible.")
    raise SmokeFailure(f"Tab did not reach {label}.")


def check_link_target(link: Locator, path: str) -> None:
    if not link.is_visible() or link.get_attribute("href") != path:
        raise SmokeFailure("An expected sandbox link is missing or has the wrong target.")


def tab_to_contracts(page: Page) -> None:
    contracts = page.get_by_role("link", name="Verträge", exact=True)
    check_link_target(contracts, "/contracts/")
    tab_to(page, contracts, "Verträge")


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
    tab_to_contracts(page)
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


def check_roster_search_button(page: Page, width: int) -> None:
    search = page.get_by_role("main").get_by_role("search")
    button = search.get_by_role("button", name="Suchen", exact=True)
    fits = button.is_visible() and button.evaluate(
        """button => {
            const range = document.createRange();
            const walker = document.createTreeWalker(button, NodeFilter.SHOW_TEXT);
            const text = [];
            while (walker.nextNode()) {
                range.selectNodeContents(walker.currentNode);
                text.push(...Array.from(range.getClientRects()).filter(rect => rect.width > 0));
            }
            const box = button.getBoundingClientRect();
            const form = button.form.getBoundingClientRect();
            const style = getComputedStyle(button);
            const left = box.left + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft);
            const right = box.right - parseFloat(style.borderRightWidth) - parseFloat(style.paddingRight);
            const viewport = document.documentElement.clientWidth;
            const tolerance = 1;
            return text.length > 0
                && Math.max(...text.map(rect => rect.top)) < Math.min(...text.map(rect => rect.bottom))
                && text.every(rect => rect.left >= left - tolerance
                    && rect.right <= right + tolerance
                    && rect.top >= box.top - tolerance && rect.bottom <= box.bottom + tolerance)
                && box.left >= Math.max(0, form.left) - tolerance
                && box.right <= Math.min(viewport, form.right) + tolerance;
        }"""
    )
    if fits is not True:
        raise SmokeFailure(f"Roster search button 'Suchen' must fit on one line at {width} px.")


def check_invalid_registration(page: Page, url: str) -> None:
    page.locator("#id_email").fill("example@outside.invalid")
    submit = page.get_by_role("button", name="Code anfordern", exact=True)
    submit_with_response(page, lambda: submit.press("Enter"), url, "POST")
    page.wait_for_load_state("load")
    errors = page.locator(".errorlist")
    errors.wait_for(state="visible")
    if f"@{REGISTRATION_DOMAIN}" not in errors.inner_text():
        raise SmokeFailure(f"The registration error did not mention @{REGISTRATION_DOMAIN}.")


def follow_member_link(page: Page, link: Locator, origin: str, label: str, path: str) -> None:
    reach_by_keyboard(page, link, label)
    follow_link(page, link, origin, path)


def member_subpath(link: Locator, label: str) -> str:
    path = link.get_attribute("href") if link.is_visible() else None
    if path is None or MEMBER_SUBPATH.fullmatch(path) is None:
        raise SmokeFailure(f"{label} does not link to a sandbox member page.")
    return path


def same_member_target(actual: str, expected: str) -> bool:
    path, separator, query = actual.partition("?")
    expected_path, expected_separator, expected_query = expected.partition("?")
    return (path, separator) == (expected_path, expected_separator) and sorted(
        query.split("&")
    ) == sorted(expected_query.split("&"))


def check_member_return(page: Page, origin: str, list_path: str, member_id: str) -> None:
    main = page.get_by_role("main")
    back = main.get_by_role("link", name="Zur Liste", exact=True)
    href = back.get_attribute("href") if back.is_visible() else None
    target, _, fragment = (href or "").partition("#")
    if fragment != member_id or not same_member_target(target, list_path):
        raise SmokeFailure("Zur Liste did not preserve the list target and member anchor.")

    reach_by_keyboard(page, back, "Zur Liste")
    submit_with_response(page, lambda: page.keyboard.press("Enter"), f"{origin}{target}", "GET")
    page.wait_for_url(f"{origin}{target}#{member_id}", wait_until="load")
    result = main.locator(f"a#{member_id}[href]")
    if not result.is_visible() or not result.evaluate(
        "element => element === document.activeElement"
    ):
        raise SmokeFailure("Zur Liste did not focus the member result.")
    if not result.evaluate(
        """element => {
            const box = element.getBoundingClientRect();
            const viewport = document.documentElement;
            return box.top >= 0 && box.bottom <= viewport.clientHeight
                && box.left >= 0 && box.right <= viewport.clientWidth;
        }"""
    ):
        raise SmokeFailure("Zur Liste left the member result outside the viewport.")


def check_member_search(
    page: Page,
    origin: str,
    width: int,
    last_name: str,
    detail_path: str,
    member_id: str,
    submit_redirect: Callable[[Callable[[], None], str, str | re.Pattern[str]], str],
) -> None:
    main = page.get_by_role("main")
    query = main.get_by_label("Name", exact=True)
    search = main.get_by_role("button", name="Suchen", exact=True)
    result = main.get_by_text(re.compile(rf"\b{re.escape(last_name)}\b"))
    empty = main.get_by_text(re.compile(r"^Keine Treffer\b"))
    fragment = last_name.removeprefix("Rauchtest")
    matched_path = ""
    for term in (fragment, "ZzzRauchtestOhneTreffer"):
        reach_by_keyboard(page, query, "Name")
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.insert_text(term)
        reach_by_keyboard(page, search, "Suchen")
        path = submit_redirect(
            lambda: page.keyboard.press("Enter"), MEMBERS_PATH, MEMBER_SEARCH_TARGET
        )
        check_layout(page, width)
        if query.input_value() != term:
            raise SmokeFailure("Member search did not retain the filter.")
        if term == fragment:
            if not result.first.is_visible() or empty.is_visible():
                raise SmokeFailure("Member search did not find the admitted member.")
            matched_path = path
        elif not empty.is_visible() or result.first.is_visible():
            raise SmokeFailure("Member search did not show the no-results state.")

    load_page(page, f"{origin}{matched_path}")
    if query.input_value() != fragment or not result.first.is_visible():
        raise SmokeFailure("Returning to the earlier search did not restore its filter and result.")
    check_layout(page, width)

    result_link = main.locator(f"a#{member_id}[href]")
    filtered_detail = result_link.get_attribute("href") or ""
    if not same_member_target(filtered_detail, f"{detail_path}?{matched_path.partition('?')[2]}"):
        raise SmokeFailure("Member result did not preserve the search query.")
    reach_by_keyboard(page, result_link, "member result")
    submit_with_response(
        page, lambda: page.keyboard.press("Enter"), f"{origin}{filtered_detail}", "GET"
    )
    page.wait_for_url(f"{origin}{filtered_detail}", wait_until="load")
    check_layout(page, width)
    check_member_return(page, origin, matched_path, member_id)
    if query.input_value() != fragment or not result.first.is_visible():
        raise SmokeFailure("Zur Liste did not restore the member search filter and result.")
    check_layout(page, width)


def check_members(
    page: Page,
    origin: str,
    width: int,
    submit_redirect: Callable[[Callable[[], None], str, str | re.Pattern[str]], str],
) -> None:
    menu = page.locator("summary").filter(has_text=re.compile(r"^\s*Menü\s*$"))
    tab_to_contracts(page)
    if width == 390:
        tab_to(page, menu, "Menü")
        page.keyboard.press("Enter")
        check_layout(page, width)
    members = page.get_by_role("navigation").get_by_role("link", name="Mitglieder", exact=True)
    follow_member_link(page, members, origin, "Mitglieder", MEMBERS_PATH)
    check_layout(page, width)

    main = page.get_by_role("main")
    admit = main.get_by_role("link", name="Mitglied aufnehmen", exact=True)
    admission_path = member_subpath(admit, "Mitglied aufnehmen")
    follow_member_link(page, admit, origin, "Mitglied aufnehmen", admission_path)
    check_layout(page, width)

    first = main.get_by_label("Vorname:", exact=True)
    last = main.get_by_label("Nachname:", exact=True)
    joined = main.get_by_label("Eintritt:", exact=True)
    save = main.get_by_role("button", name="Speichern", exact=True)
    required = all(
        field.evaluate("field => field.willValidate && field.validity.valueMissing")
        for field in (first, last, joined)
    )
    required_count = save.evaluate(
        "button => Array.from(button.form.elements).filter(field => field.required).length"
    )
    if joined.get_attribute("type") != "date" or not required or required_count != 3:
        raise SmokeFailure("Admission must require only Vorname, Nachname and a date for Eintritt.")
    reach_by_keyboard(page, save, "Speichern")
    page.keyboard.press("Enter")
    if page.url != f"{origin}{admission_path}" or not any(
        field.evaluate(
            "field => field === document.activeElement && Boolean(field.validationMessage)"
        )
        for field in (first, last, joined)
    ):
        raise SmokeFailure("An empty admission did not explain the missing required value.")
    check_layout(page, width)

    last_name = "RauchtestMobil" if width == 390 else "RauchtestDesktop"
    first_name = "Testmitglied"
    reach_by_keyboard(page, first, "Vorname")
    page.keyboard.insert_text(first_name)
    reach_by_keyboard(page, last, "Nachname")
    page.keyboard.insert_text(last_name)
    reach_by_keyboard(page, joined, "Eintritt")
    joined.fill("2024-01-15")
    reach_by_keyboard(page, save, "Speichern")
    detail_path = submit_redirect(
        lambda: page.keyboard.press("Enter"), admission_path, MEMBER_DETAIL_TARGET
    )
    member_id = f"member-{detail_path.removeprefix(MEMBERS_PATH).removesuffix('/')}"
    check_layout(page, width)
    detail = main.inner_text()
    if first_name not in detail or last_name not in detail:
        raise SmokeFailure("Speichern did not open the admitted member's detail page.")

    edit = main.get_by_role("link", name="Bearbeiten", exact=True)
    edit_path = member_subpath(edit, "Bearbeiten")
    if edit_path in (admission_path, detail_path):
        raise SmokeFailure("Bearbeiten does not link to a distinct edit page.")
    follow_member_link(page, edit, origin, "Bearbeiten", edit_path)
    check_layout(page, width)
    if last.input_value() != last_name:
        raise SmokeFailure("Bearbeiten did not load the saved member name.")
    reach_by_keyboard(page, last, "Nachname")
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.insert_text("VerworfenerRauchtest")
    cancel = main.get_by_role("link", name="Abbrechen", exact=True)
    follow_member_link(page, cancel, origin, "Abbrechen", detail_path)
    check_layout(page, width)
    detail = main.inner_text()
    if last_name not in detail or "VerworfenerRauchtest" in detail:
        raise SmokeFailure("Abbrechen did not preserve the saved member name.")

    check_member_return(page, origin, MEMBERS_PATH, member_id)
    check_layout(page, width)
    check_member_search(page, origin, width, last_name, detail_path, member_id, submit_redirect)


def check_page(
    page: Page,
    origin: str,
    width: int,
    password: str,
    submit_auth: Callable[[Callable[[], None], str], None],
    submit_redirect: Callable[[Callable[[], None], str, str | re.Pattern[str]], str],
    *,
    registration_enabled: bool = False,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    register_url = f"{origin}{REGISTRATION_PATH}"
    if not registration_enabled:
        load_page(page, register_url, status=404)
        load_page(page, f"{register_url}confirm/", status=404)
    url = f"{origin}/"
    load_page(page, url)
    check_login(page)
    check_layout(page, width)
    register = page.get_by_role("link", name="Registrieren", exact=True)
    if registration_enabled:
        check_link_target(register, REGISTRATION_PATH)
        reach_by_keyboard(page, register, "Registrieren")
        check_page_layout(page, register_url, "Registrierung", width)
        check_invalid_registration(page, register_url)
        return
    if register.count() or page.locator(f'a[href="{REGISTRATION_PATH}"]').count():
        raise SmokeFailure("The login page exposes a registration link while signup is disabled.")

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
    ):
        check_page_layout(page, f"{origin}{path}", heading, width)
    check_page_layout(page, f"{origin}/rosters/", "Abteilungslisten", width)
    check_roster_search_button(page, width)
    load_page(page, f"{origin}/overview/")
    check_overview(page, origin, width)

    menu = page.locator("summary").filter(has_text=re.compile(r"^\s*Menü\s*$"))
    nav = page.get_by_role("navigation")
    accounts = nav.get_by_role("link", name="Konten", exact=True)
    if width == 390:
        if not menu.is_visible() or accounts.is_visible():
            raise SmokeFailure("The mobile navigation is not collapsed behind Menü.")
        menu.press("Enter")
        check_layout(page, width)
    elif page.locator("summary:visible").count():
        raise SmokeFailure("A collapsible menu is visible at desktop width.")
    follow_link(page, accounts, origin, "/accounts/")
    load_page(page, f"{origin}/samples/")
    check_samples(page)
    check_layout(page, width)

    check_members(page, origin, width, submit_redirect)
    load_page(page, f"{origin}/samples/")
    logout = page.get_by_role("button", name="Abmelden", exact=True)
    tab_to_contracts(page)
    if width == 390:
        tab_to(page, menu, "Menü")
        page.keyboard.press("Enter")
        check_layout(page, width)
    members = nav.get_by_role("link", name="Mitglieder", exact=True)
    overview = nav.get_by_role("link", name="Meine Rollen", exact=True)
    tab_to(page, overview, "Meine Rollen", skip=members)
    for label, path in (
        ("Konten", "/accounts/"),
        ("Runde Geburtstage", "/reports/birthdays/"),
        ("Abteilungslisten", "/rosters/"),
    ):
        link = nav.get_by_role("link", name=label, exact=True)
        check_link_target(link, path)
        tab_to(page, link, label, skip=members)
    tab_to(page, logout, "Abmelden", skip=members)
    submit_auth(lambda: page.keyboard.press("Enter"), "/logout/")
    check_login(page)
    check_layout(page, width)


def check_context(
    context: BrowserContext,
    origin: str,
    password: str,
    browser_error: type[Exception],
    *,
    registration_enabled: bool = False,
) -> None:
    failure: str | None = None
    url = f"{origin}/"
    expected_post: str | None = None
    expected_location: str | re.Pattern[str] = ""
    redirect_target: str | None = None

    def handle_route(route: Route) -> None:
        nonlocal redirect_target, failure
        try:
            request = route.request
            is_expected_post = (
                expected_post is not None
                and request.url == f"{origin}{expected_post}"
                and request.method == "POST"
                and request.is_navigation_request()
                and request.frame == page.main_frame
                and redirect_target is None
            )
            if not request.url.startswith(url):
                failure = "Blocked a request outside the sandbox origin."
            elif (
                request.url.startswith(f"{origin}{MEMBERS_PATH}")
                and request.method not in ("GET", "HEAD")
                and not is_expected_post
            ):
                failure = "Blocked an unexpected member write."
            elif failure is None:
                # Browser routing does not intercept subsequent hops of redirects.
                response = route.fetch(max_redirects=0, timeout=TIMEOUT_MS)
                try:
                    if not 300 <= response.status < 400:
                        route.fulfill(response=response)
                        return
                    if is_expected_post and response.status == 302:
                        location = response.headers.get("location", "")
                        allowed = (
                            location == expected_location
                            if isinstance(expected_location, str)
                            else location != expected_post
                            and expected_location.fullmatch(location) is not None
                        )
                        if allowed:
                            redirect_target = location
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

    def submit_redirect(
        action: Callable[[], None], path: str, target: str | re.Pattern[str]
    ) -> str:
        nonlocal expected_post, expected_location, redirect_target
        post_url = f"{origin}{path}"
        expected_post = path
        expected_location = target
        redirect_target = None
        try:
            # The POST response can arrive before Chromium commits its navigation.
            with page.expect_event(
                "framenavigated",
                predicate=lambda frame: frame == page.main_frame and frame.url == post_url,
            ):
                submit_with_response(page, action, post_url, "POST")
                location = redirect_target
                if location is None:
                    raise SmokeFailure("The expected sandbox POST redirect did not occur.")
        finally:
            expected_post = None
            expected_location = ""
            redirect_target = None
        # A fresh browser navigation sends session cookies and passes through the same gate.
        load_page(page, f"{origin}{location}")
        return location

    def submit_auth(action: Callable[[], None], path: str) -> None:
        submit_redirect(action, path, AUTH_REDIRECTS[path])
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
            check_page(
                page,
                origin,
                width,
                password,
                submit_auth,
                submit_redirect,
                registration_enabled=registration_enabled,
            )
        finally:
            if failure is not None:
                raise SmokeFailure(failure)


def fail(message: str) -> int:
    print(f"Browser smoke failed: {message}", file=sys.stderr)
    return 1


def main(args: Sequence[str]) -> int:
    registration_enabled = list(args[1:]) == ["--registration-enabled"]
    if len(args) != 1 and not registration_enabled:
        return fail(
            "Usage: browser_smoke.py 127.0.0.1:PORT [--registration-enabled] "
            "(smoke password on stdin)"
        )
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
                    check_context(
                        context,
                        origin,
                        password,
                        sync_api.Error,
                        registration_enabled=registration_enabled,
                    )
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
