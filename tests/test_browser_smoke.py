import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, call, patch

from tools.browser_smoke import main, origin_from_address

ADDRESS = "127.0.0.1:49152"
ORIGIN = f"http://{ADDRESS}"
PRIVATE_DETAIL = "untrusted-response-detail"


class BrowserError(Exception):
    pass


class BrowserTimeout(BrowserError):
    pass


class OriginTests(unittest.TestCase):
    def test_accepts_canonical_loopback_with_valid_port(self) -> None:
        for port in (1, 49152, 65535):
            with self.subTest(port=port):
                self.assertEqual(
                    origin_from_address(f"127.0.0.1:{port}"), f"http://127.0.0.1:{port}"
                )
        self.assertEqual(origin_from_address("127.0.0.1:80"), "http://127.0.0.1")

    def test_rejects_noncanonical_addresses(self) -> None:
        for address in (
            "",
            "127.0.0.1",
            "127.0.0.1:0",
            "127.0.0.1:65536",
            "127.0.0.1:080",
            "127.0.0.1:+80",
            "127.0.0.1:８０",
            "127.0.0.1:80\n",
            " 127.0.0.1:80",
            "localhost:80",
            "127.0.0.2:80",
            "127.1:80",
            "[::1]:80",
            "0.0.0.0:80",
            "http://127.0.0.1:80",
            "127.0.0.1:80/",
            "127.0.0.1:80?x",
            "127.0.0.1:80#x",
            "127.0.0.1:80@example.invalid",
        ):
            with self.subTest(address=address), self.assertRaises(ValueError):
                origin_from_address(address)


class BrowserSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api = MagicMock(Error=BrowserError, TimeoutError=BrowserTimeout)
        self.playwright = self.api.sync_playwright.return_value.__enter__.return_value
        self.browser = self.playwright.chromium.launch.return_value
        self.context = self.browser.new_context.return_value
        self.page = self.context.new_page.return_value
        self.page.goto.return_value.status = 200
        self.page.url = f"{ORIGIN}/"
        self.banner = MagicMock()
        self.banner.is_visible.return_value = True
        self.banner.inner_text.return_value = "DEV · Lokale Entwicklung · Nur Testdaten"
        self.layout = MagicMock()
        self.layout.evaluate.return_value = True
        self.rows = MagicMock()
        self.rows.count.return_value = 3
        self.samples = []
        for code, label in (
            ("demo-1", "Fußball"),
            ("demo-2", "Tischtennis"),
            ("demo-3", "Volleyball"),
        ):
            row = MagicMock()
            row.is_visible.return_value = True
            row.locator.return_value.is_visible.return_value = True
            row.locator.return_value.inner_text.return_value = code
            row.inner_text.return_value = code + label
            self.samples.append(row)
        self.rows.nth.side_effect = self.samples.__getitem__
        self.page.locator.side_effect = {
            "header": self.banner,
            "main li": self.rows,
            "html": self.layout,
        }.__getitem__
        modules = {"playwright": MagicMock(sync_api=self.api)}
        self.enterContext(patch.dict("sys.modules", modules))

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            status = main(args)
        return status, stdout.getvalue(), stderr.getvalue()

    def assert_failure(self, detail: str) -> None:
        status, stdout, stderr = self.run_cli(ADDRESS)
        self.assertNotEqual(status, 0)
        self.assertEqual(stdout, "")
        self.assertIn(detail, stderr)
        self.assertNotIn(PRIVATE_DETAIL, stderr)

    def test_checks_both_viewports_in_an_isolated_chrome_context(self) -> None:
        status, stdout, stderr = self.run_cli(ADDRESS)
        self.assertEqual((status, stderr), (0, ""))
        self.assertIn("passed", stdout)
        launch = self.playwright.chromium.launch.call_args.kwargs
        self.assertEqual((launch["channel"], launch["headless"]), ("chrome", True))
        self.assertGreaterEqual(launch["timeout"], 30_000)
        self.assertEqual(self.context.set_default_timeout.call_args.args, (5_000,))
        self.assertEqual(self.browser.new_context.call_args.kwargs["service_workers"], "block")
        self.assertEqual(
            [entry.args[0]["width"] for entry in self.page.set_viewport_size.call_args_list],
            [390, 1440],
        )
        self.assertEqual(
            [entry.args for entry in self.page.goto.call_args_list], [(f"{ORIGIN}/",)] * 2
        )
        self.assertEqual(self.layout.evaluate.call_count, 2)
        self.browser.close.assert_called_once_with()
        self.context.close.assert_called_once_with()

    def test_refuses_bad_input_before_loading_browser(self) -> None:
        for args in ((), (f"https://example.invalid/{PRIVATE_DETAIL}",), (ADDRESS, "extra")):
            with self.subTest(args=args):
                status, stdout, stderr = self.run_cli(*args)
                self.assertNotEqual(status, 0)
                self.assertEqual(stdout, "")
                self.assertNotIn(PRIVATE_DETAIL, stderr)
        self.api.sync_playwright.assert_not_called()

    def test_missing_playwright_and_missing_chrome_fail_safely(self) -> None:
        with patch.dict("sys.modules", {"playwright": None}):
            self.assert_failure("Playwright")
        self.playwright.chromium.launch.side_effect = BrowserError(PRIVATE_DETAIL)
        self.assert_failure("Chrome")

    def test_timeout_and_non_200_fail_fast(self) -> None:
        self.page.goto.side_effect = BrowserTimeout(PRIVATE_DETAIL)
        self.assert_failure("timed out")
        self.assertEqual(self.page.goto.call_count, 1)
        self.page.goto.reset_mock(side_effect=True)
        self.page.goto.return_value.status = 503
        self.assert_failure("HTTP 200")
        self.assertEqual(self.page.goto.call_count, 1)
        self.page.goto.return_value = None
        self.assert_failure("HTTP 200")

    def test_missing_banner_or_mismatched_sample_fails(self) -> None:
        self.banner.is_visible.return_value = False
        self.assert_failure("DEV banner")
        self.banner.is_visible.return_value = True
        self.samples[1].inner_text.return_value = f"demo-2{PRIVATE_DETAIL}"
        self.assert_failure("sample")

    def test_rejects_mobile_and_desktop_overflow(self) -> None:
        self.layout.evaluate.return_value = False
        self.assert_failure("overflow at 390 px")
        self.assertEqual(self.page.goto.call_count, 1)
        self.layout.evaluate.side_effect = [True, False]
        self.assert_failure("overflow at 1440 px")

    def test_aborts_off_origin_requests_and_fails_even_if_page_loads(self) -> None:
        for url in (
            f"https://example.invalid/{PRIVATE_DETAIL}",
            f"http://127.0.0.1:49153/{PRIVATE_DETAIL}",
            f"https://{ADDRESS}/{PRIVATE_DETAIL}",
            f"{ORIGIN}@example.invalid/{PRIVATE_DETAIL}",
        ):
            with self.subTest(url=url):
                route = MagicMock()
                route.request.url = url

                def goto(*args: object, attempted: MagicMock = route, **kwargs: object) -> object:
                    pattern, handler = self.context.route.call_args.args
                    self.assertEqual(pattern, "**/*")
                    handler(attempted)
                    return self.page.goto.return_value

                self.page.goto.side_effect = goto
                self.assert_failure("outside the sandbox origin")
                route.abort.assert_called_once()
                route.fetch.assert_not_called()
                route.continue_.assert_not_called()

    def test_blocks_websockets_without_connecting_to_the_server(self) -> None:
        socket = MagicMock()

        def goto(*args: object, **kwargs: object) -> object:
            self.context.route_web_socket.call_args.args[1](socket)
            return self.page.goto.return_value

        self.page.goto.side_effect = goto
        self.assert_failure("WebSocket")
        socket.close.assert_called_once_with()
        socket.connect_to_server.assert_not_called()

    def test_fetches_same_origin_without_following_or_fulfilling_redirects(self) -> None:
        route = MagicMock()
        route.request.url = f"{ORIGIN}/"
        response = route.fetch.return_value

        def goto(*args: object, **kwargs: object) -> object:
            self.context.route.call_args.args[1](route)
            return self.page.goto.return_value

        self.page.goto.side_effect = goto
        response.status = 200
        self.assertEqual(self.run_cli(ADDRESS)[0], 0)
        self.assertEqual(route.fulfill.call_args_list, [call(response=response)] * 2)
        self.assertEqual(route.fetch.call_args.kwargs["max_redirects"], 0)
        route.fulfill.reset_mock()
        response.status = 302
        self.assert_failure("redirect")
        route.fulfill.assert_not_called()
        route.abort.assert_called_once()
