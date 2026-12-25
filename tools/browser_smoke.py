"""Check the rendered sandbox in Chrome against a disposable loopback stack."""

from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from contextlib import suppress
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Route, WebSocketRoute

TIMEOUT_MS = 5_000
LAUNCH_TIMEOUT_MS = 30_000
VIEWPORT_WIDTHS = (390, 1440)
SAMPLES = {"demo-1": "Fußball", "demo-2": "Tischtennis", "demo-3": "Volleyball"}
DEV_BANNER = "DEV · Lokale Entwicklung · Nur Testdaten"


class SmokeFailure(Exception):
    """A check failed with a message that is safe to log."""


def origin_from_address(address: str) -> str:
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", address)
    if match is None or int(match[1]) > 65_535:
        raise ValueError("Expected a canonical 127.0.0.1:PORT address (port 1–65535).")
    # Chromium omits the default HTTP port when serializing URLs.
    return "http://127.0.0.1" if match[1] == "80" else f"http://{address}"


def check_page(page: Page, url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    response = page.goto(url, wait_until="load")
    if response is None or response.status != 200 or page.url != url:
        raise SmokeFailure("Sandbox root did not load with HTTP 200.")

    banner = page.locator("header")
    if not banner.is_visible() or " ".join(banner.inner_text().split()) != DEV_BANNER:
        raise SmokeFailure("The sandbox DEV banner is missing or incorrect.")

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

    fits: object = page.locator("html").evaluate(
        "html => Math.max(html.scrollWidth, document.body.scrollWidth) <= html.clientWidth"
    )
    if fits is not True:
        raise SmokeFailure(f"Horizontal overflow at {width} px.")


def check_context(context: BrowserContext, origin: str, browser_error: type[Exception]) -> None:
    failure: str | None = None
    url = f"{origin}/"

    def handle_route(route: Route) -> None:
        nonlocal failure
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
    for width in VIEWPORT_WIDTHS:
        try:
            check_page(page, url, width)
        finally:
            if failure is not None:
                raise SmokeFailure(failure)


def fail(message: str) -> int:
    print(f"Browser smoke failed: {message}", file=sys.stderr)
    return 1


def main(args: Sequence[str]) -> int:
    if len(args) != 1:
        return fail("Usage: browser_smoke.py 127.0.0.1:PORT")
    try:
        origin = origin_from_address(args[0])
    except ValueError as exc:
        return fail(str(exc))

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
                    check_context(context, origin, sync_api.Error)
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
