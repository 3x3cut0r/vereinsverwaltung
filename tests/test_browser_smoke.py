import io
import re
import secrets
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, call, patch

from tools.browser_smoke import TIMEOUT_MS, main, origin_from_address

ADDRESS = "127.0.0.1:49152"
ORIGIN = f"http://{ADDRESS}"
PRIVATE_DETAIL = "untrusted-response-detail"
MEMBER_LIST = "/members/"
MEMBER_NEW = "/members/new/"
MEMBER_DETAIL = "/members/1/"
MEMBER_EDIT = "/members/1/edit/"
MEMBER_ANCHOR = "#member-1"
ROSTER_LIST = "/rosters/"
NEW_PAGES = {
    "/accounts/": "Konten",
    "/accounts/new/": "Konto anlegen",
    ROSTER_LIST: "Abteilungslisten",
}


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
        self.page.goto.side_effect = self.goto
        self.page.url = f"{ORIGIN}/"
        self.page.go_back.side_effect = self.go_back
        self.credential = secrets.token_urlsafe(32)
        self.login_route = self.auth_route("/", "/overview/")
        self.logout_route = self.auth_route("/logout/", "/")
        self.logged_out_response: MagicMock = self.context.request.get.return_value
        self.logged_out_response.status = 302
        self.logged_out_response.headers = {"location": "/?next=/overview/"}
        self.landing_route: MagicMock | None = None
        self.query = MagicMock()
        self.query.input_value.return_value = "Admin"
        self.query.press.side_effect = lambda _: self.navigate(
            f"/overview/?q={self.query.fill.call_args.args[0]}"
        )
        self.role = MagicMock()
        self.role.is_visible.side_effect = lambda: not self.page.url.endswith("?q=xyz")
        self.role.get_attribute.return_value = "/roles/administrator/?q=Admin"
        self.role.press.side_effect = lambda _: self.navigate(self.role.get_attribute.return_value)
        self.contracts_link = MagicMock(get_attribute=MagicMock(return_value="/contracts/"))
        self.overview_link = MagicMock()
        self.accounts_link = MagicMock(get_attribute=MagicMock(return_value="/accounts/"))
        self.birthdays_link = MagicMock(get_attribute=MagicMock(return_value="/reports/birthdays/"))
        self.rosters_link = MagicMock(get_attribute=MagicMock(return_value="/rosters/"))
        self.register_link = MagicMock(get_attribute=MagicMock(return_value="/register/"))
        self.register_link.count.return_value = 0
        self.register_path_response = MagicMock(status=404)
        self.register_route = self.auth_route("/register/", "/register/confirm/")
        self.register_route.fetch.return_value.status = 200
        self.register_button = MagicMock()
        self.register_button.press.side_effect = self.submit_registration
        self.email = MagicMock()
        self.registration_error = MagicMock(
            inner_text=MagicMock(return_value="Nur Adressen mit @music.example")
        )
        self.registration_submissions: list[tuple[int, int]] = []
        self.home_link = MagicMock(get_attribute=MagicMock(return_value="/overview/"))
        self.not_found = MagicMock(status=404)
        self.error_heading = MagicMock()
        self.new_heading = MagicMock()
        heading = MagicMock()
        page_headings = {**NEW_PAGES, "/register/": "Registrierung"}

        def filter_heading(*, has_text: re.Pattern[str]) -> MagicMock:
            path = self.page.url.removeprefix(ORIGIN)
            if path in page_headings:
                if has_text.fullmatch(page_headings[path]) is None:
                    return MagicMock(is_visible=MagicMock(return_value=False))
                return self.new_heading
            return self.error_heading if has_text.search("Nicht gefunden") else MagicMock()

        heading.filter.side_effect = filter_heading
        self.menu = MagicMock()
        self.menu.filter.return_value = self.menu
        self.menu.press.side_effect = lambda _: self.accounts_link.is_visible.configure_mock(
            return_value=True
        )
        self.page.set_viewport_size.side_effect = lambda viewport: (
            self.accounts_link.is_visible.configure_mock(return_value=viewport["width"] != 390)
        )
        self.accounts_link.press.side_effect = lambda _: self.navigate("/accounts/")
        self.login_button = MagicMock()
        self.login_button.evaluate.side_effect = ["plain", True, "outline"] * 2
        self.login_button.press.side_effect = lambda _: self.handle(self.login_route)
        self.logout = MagicMock()
        self.logout.press.side_effect = lambda _: self.handle(self.logout_route)
        self.members_link = self.member_link(MEMBER_LIST)
        self.nav_order = [
            self.overview_link,
            self.accounts_link,
            self.members_link,
            self.birthdays_link,
            self.rosters_link,
            self.logout,
        ]
        self.keys: list[tuple[int, str, str]] = []
        self.tab_order: list[MagicMock] = []
        self.focus: MagicMock | None = None
        for control in (
            self.menu,
            self.contracts_link,
            *self.nav_order,
            self.home_link,
            self.register_link,
        ):
            control.evaluate.side_effect = lambda script, element=control: self.evaluate_focus(
                element, script
            )
        self.page.keyboard.press.side_effect = self.press_key
        self.page.keyboard.insert_text.side_effect = self.insert_text
        self.setup_member_controls()
        nav = MagicMock()
        nav.get_by_role.side_effect = lambda _, *, name, **__: {
            "Meine Rollen": self.overview_link,
            "Konten": self.accounts_link,
            "Mitglieder": self.members_link,
            "Runde Geburtstage": self.birthdays_link,
            "Abteilungslisten": self.rosters_link,
        }[name]
        self.page.get_by_role.side_effect = lambda role, *, name=None, **_: {
            ("button", "Anmelden"): self.login_button,
            ("button", "Abmelden"): self.logout,
            ("button", "Code anfordern"): self.register_button,
            ("link", "Administration"): self.role,
            ("link", "Zur Startseite"): self.home_link,
            ("link", "Registrieren"): self.register_link,
            ("link", "Verträge"): self.contracts_link,
            ("navigation", None): nav,
            ("main", None): self.member_main,
            ("alert", None): MagicMock(inner_text=MagicMock(return_value="Synthetic alert")),
        }[role, name]
        self.page.expect_response.return_value.__enter__.return_value.value.status = 200
        self.banner = MagicMock()
        self.banner.is_visible.return_value = True
        self.banner.inner_text.return_value = "DEV · Lokale Entwicklung · Nur Testdaten"
        self.layout = MagicMock()
        self.layout.evaluate.return_value = True
        self.layouts: list[tuple[int, str]] = []
        self.layout.evaluate.side_effect = self.record_layout
        self.roster_search_button = MagicMock()
        self.roster_search_button.is_visible.return_value = True
        self.roster_search_button.evaluate.return_value = True
        self.roster_search_layouts: list[tuple[int, str]] = []
        self.roster_search_button.evaluate.side_effect = self.record_roster_search_layout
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
        self.controls = {
            "header": self.banner,
            "main li": self.rows,
            "main code": MagicMock(count=MagicMock(return_value=0)),
            "html": self.layout,
            "summary": self.menu,
            "summary:visible": MagicMock(count=MagicMock(return_value=0)),
            "input[name=q]": self.query,
            "#id_email": self.email,
            'a[href="/register/"]': self.register_link,
            ".errorlist": self.registration_error,
            "h1": heading,
        }
        self.page.locator.side_effect = lambda selector: self.controls.setdefault(
            selector, MagicMock()
        )
        modules = {"playwright": MagicMock(sync_api=self.api)}
        self.enterContext(patch.dict("sys.modules", modules))

    def member_link(self, path: str) -> MagicMock:
        link = MagicMock()
        link.get_attribute.return_value = path
        link.press.side_effect = lambda _: self.navigate_member_get(path)
        link.evaluate.side_effect = lambda script: self.evaluate_focus(link, script)
        return link

    def evaluate_focus(self, control: MagicMock, script: str) -> bool | str:
        focused = self.focus is control
        if "getComputedStyle" in script:
            return "outline" if focused else "plain"
        return focused

    def evaluate_member_field(self, control: MagicMock, script: str) -> bool | str:
        if "valueMissing" in script:
            return not self.member_inputs[control]
        if "validationMessage" in script:
            return not self.member_inputs[control] and self.focus is control
        return self.evaluate_focus(control, script)

    def setup_member_controls(self) -> None:
        self.admit_link = self.member_link(MEMBER_NEW)
        self.edit_link = self.member_link(MEMBER_EDIT)
        self.cancel_link = self.member_link(MEMBER_DETAIL)
        self.member_back_link = self.member_link(f"{MEMBER_LIST}{MEMBER_ANCHOR}")
        self.member_result_link = self.member_link(MEMBER_DETAIL)
        self.member_result_focused = True
        self.member_result_in_view = True
        self.member_result_link.evaluate.side_effect = lambda script: (
            self.member_result_in_view
            if "getBoundingClientRect" in script
            else self.evaluate_focus(self.member_result_link, script)
        )
        self.admission_route = self.auth_route(MEMBER_NEW, MEMBER_DETAIL)
        self.member_search_route = self.auth_route(MEMBER_LIST, "")
        self.member_save = MagicMock()
        self.member_search = MagicMock()
        self.member_fields = {label: MagicMock() for label in ("Vorname", "Nachname", "Eintritt")}
        self.member_query = MagicMock()
        self.member_inputs = dict.fromkeys((*self.member_fields.values(), self.member_query), "")
        self.saved_member: dict[MagicMock, str] = {}
        self.member_search_terms: dict[str, str] = {}
        for field in self.member_inputs:
            field.evaluate.side_effect = lambda script, control=field: self.evaluate_member_field(
                control, script
            )
            field.input_value.side_effect = lambda control=field: self.member_inputs[control]
        joined = self.member_fields["Eintritt"]
        joined.get_attribute.return_value = "date"
        joined.fill.side_effect = lambda value: self.member_inputs.__setitem__(joined, value)
        self.member_save.evaluate.side_effect = lambda script: (
            len(self.member_fields)
            if "button.form.elements" in script
            else self.evaluate_focus(self.member_save, script)
        )
        self.member_search.evaluate.side_effect = lambda script: self.evaluate_focus(
            self.member_search, script
        )
        self.member_main = MagicMock()
        self.member_main.locator.side_effect = {
            "a#member-1[href]": self.member_result_link
        }.__getitem__
        roster_search = MagicMock()
        roster_search.get_by_role.side_effect = lambda role, *, name, exact: {
            ("button", "Suchen", True): self.roster_search_button,
        }[role, name, exact]
        self.member_main.get_by_role.side_effect = lambda role, *, name=None, **_: {
            ("search", None): roster_search,
            ("link", "Mitglied aufnehmen"): self.admit_link,
            ("link", "Bearbeiten"): self.edit_link,
            ("link", "Abbrechen"): self.cancel_link,
            ("link", "Zur Liste"): self.member_back_link,
            ("button", "Speichern"): self.member_save,
            ("button", "Suchen"): self.member_search,
        }[role, name]
        self.member_main.get_by_label.side_effect = lambda label, **_: {
            **{f"{name}:": field for name, field in self.member_fields.items()},
            "Name": self.member_query,
        }[label]
        self.member_main.inner_text.side_effect = lambda: " ".join(self.saved_member.values())
        self.member_main.get_by_text.side_effect = self.member_search_result

    def member_search_result(self, pattern: re.Pattern[str]) -> MagicMock:
        result = MagicMock()
        result.first = result

        def is_visible() -> bool:
            last_name = self.saved_member.get(self.member_fields["Nachname"], "")
            term = self.member_inputs[self.member_query]
            text = last_name if term in last_name else "Keine Treffer"
            return pattern.search(text) is not None

        result.is_visible.side_effect = is_visible
        return result

    def navigate_member_get(self, path: str) -> None:
        self.navigate(path)
        self.record_navigation_response(MagicMock(url=self.page.url.split("#")[0], method="GET"))

    def record_navigation_response(self, request: MagicMock, status: int = 200) -> None:
        request.is_navigation_request.return_value = True
        response = self.page.expect_response.return_value.__enter__.return_value.value
        response.url = request.url
        response.request = request
        response.status = status
        self.assertTrue(self.page.expect_response.call_args.args[0](response))

    def submit_admission(self) -> None:
        for field in self.member_fields.values():
            if not self.member_inputs[field]:
                self.focus = field
                return
        self.saved_member = {
            field: self.member_inputs[field] for field in self.member_fields.values()
        }
        self.handle(self.admission_route)
        self.record_navigation_response(self.admission_route.request)

    def insert_text(self, text: str) -> None:
        if self.focus is not None and self.focus in self.member_inputs:
            self.member_inputs[self.focus] += text

    def go_back(self, **_: object) -> None:
        self.goto(f"{ORIGIN}/overview/?q=Admin")

    def submit_registration(self, _: str) -> None:
        self.assertEqual(self.page.url, f"{ORIGIN}/register/")
        self.assertEqual(self.email.fill.call_args, call("example@outside.invalid"))
        width = self.page.set_viewport_size.call_args.args[0]["width"]
        self.registration_submissions.append((width, self.login_route.fetch.call_count))
        self.handle(self.register_route)
        self.record_navigation_response(
            self.register_route.request, self.register_route.fetch.return_value.status
        )

    def navigate(self, path: str) -> None:
        self.page.url = f"{ORIGIN}{path}"
        self.focus = None
        self.tab_order = []
        if path == "/":
            self.tab_order = [MagicMock(), self.login_button, self.register_link]
        elif path == "/roles/board/":
            self.tab_order = [self.contracts_link, self.home_link]
        elif path == "/samples/":
            if self.page.set_viewport_size.call_args.args[0]["width"] == 390:
                self.tab_order = [self.contracts_link, self.menu]
                self.accounts_link.is_visible.return_value = False
            else:
                self.tab_order = [self.contracts_link, *self.nav_order]
        elif path == MEMBER_NEW:
            self.tab_order = [*self.member_fields.values(), self.member_save]
            for field in self.member_fields.values():
                self.member_inputs[field] = ""
        elif path == MEMBER_EDIT:
            self.tab_order = [*self.member_fields.values(), self.member_save, self.cancel_link]
            self.member_inputs.update(self.saved_member)
        elif path.partition("?")[0] == MEMBER_DETAIL:
            self.tab_order = [self.edit_link, self.member_back_link]
            query = path.partition("?")[2]
            filters, _, search = query.rpartition("&")
            suffix = f"?{search}&{filters}" if filters else f"?{query}" if query else ""
            self.member_back_link.get_attribute.return_value = (
                f"{MEMBER_LIST}{suffix}{MEMBER_ANCHOR}"
            )
        elif path.partition("#")[0].partition("?")[0] == MEMBER_LIST:
            self.tab_order = [
                self.member_query,
                self.member_search,
                self.admit_link,
                self.member_result_link,
            ]
            query = path.partition("#")[0].partition("?")[2]
            suffix = f"?{query}" if query else ""
            self.member_result_link.get_attribute.return_value = f"{MEMBER_DETAIL}{suffix}"
            self.member_inputs[self.member_query] = self.member_search_terms.get(path, "")
            if path.endswith(MEMBER_ANCHOR) and self.member_result_focused:
                self.focus = self.member_result_link

    def press_key(self, key: str) -> None:
        width = self.page.set_viewport_size.call_args.args[0]["width"]
        self.keys.append((width, self.page.url, key))
        if key == "Tab" and self.tab_order:
            self.focus = self.tab_order.pop(0)
            if self.page.url.startswith(f"{ORIGIN}{MEMBER_LIST}"):
                self.tab_order.append(self.focus)
        elif key == "Enter" and self.focus is self.menu:
            self.accounts_link.is_visible.return_value = True
            self.tab_order = self.nav_order.copy()
        elif key == "Enter" and self.focus is self.logout:
            self.handle(self.logout_route)
        elif key == "Enter" and self.focus is self.home_link:
            self.navigate("/overview/")
        elif (
            key == "ControlOrMeta+a" and self.focus is not None and self.focus in self.member_inputs
        ):
            self.member_inputs[self.focus] = ""
        elif (
            key == "Enter" and self.focus is self.member_save and self.page.url.endswith(MEMBER_NEW)
        ):
            self.submit_admission()
        elif key == "Enter" and self.focus is self.member_search:
            handle = f"{len(self.member_search_terms):043d}"
            target = f"{MEMBER_LIST}?date=2025-06-15&sort=number&search={handle}"
            self.member_search_terms[target] = self.member_inputs[self.member_query]
            route = self.member_search_route
            route.fetch.return_value.headers = {"location": target}
            self.handle(route)
            self.record_navigation_response(route.request)
        elif key == "Enter" and self.focus is self.member_back_link:
            query = self.page.url.partition("?")[2]
            self.navigate_member_get(self.member_back_link.get_attribute.return_value)
            self.member_inputs[self.member_query] = self.member_search_terms.get(
                f"{MEMBER_LIST}?{query}", ""
            )
        elif key == "Enter" and self.focus is self.member_result_link:
            self.navigate_member_get(self.member_result_link.get_attribute.return_value)

    def record_layout(self, _: str) -> object:
        width = self.page.set_viewport_size.call_args.args[0]["width"]
        self.layouts.append((width, self.page.url))
        return self.layout.evaluate.return_value

    def record_roster_search_layout(self, _: str) -> object:
        width = self.page.set_viewport_size.call_args.args[0]["width"]
        self.roster_search_layouts.append((width, self.page.url))
        return self.roster_search_button.evaluate.return_value

    def goto(self, url: str, **kwargs: object) -> object:
        self.navigate(url.removeprefix(ORIGIN))
        if url == f"{ORIGIN}/roles/board/":
            return self.not_found
        if url in (f"{ORIGIN}/register/", f"{ORIGIN}/register/confirm/"):
            return self.register_path_response
        if self.landing_route is not None and url == f"{ORIGIN}/overview/":
            self.handle(self.landing_route)
            if self.landing_route.abort.called:
                raise BrowserError(PRIVATE_DETAIL)
        return self.page.goto.return_value

    def auth_route(self, source: str, target: str) -> MagicMock:
        route = MagicMock()
        route.request.url = f"{ORIGIN}{source}"
        route.request.method = "POST"
        route.request.is_navigation_request.return_value = True
        route.request.frame = self.page.main_frame
        route.fetch.return_value.status = 302
        route.fetch.return_value.headers = {"location": target}
        return route

    def handle(self, route: MagicMock) -> None:
        pattern, handler = self.context.route.call_args.args
        self.assertEqual(pattern, "**/*")
        handler(route)

    def run_cli(self, *args: str, stdin: str | None = None) -> tuple[int, str, str]:
        with (
            patch("sys.stdin", io.StringIO(f"{self.credential}\n" if stdin is None else stdin)),
            redirect_stdout(io.StringIO()) as stdout,
            redirect_stderr(io.StringIO()) as stderr,
        ):
            status = main(args)
        return status, stdout.getvalue(), stderr.getvalue()

    def assert_failure(self, detail: str, *args: str) -> None:
        status, stdout, stderr = self.run_cli(ADDRESS, *args)
        self.assertNotEqual(status, 0)
        self.assertEqual(stdout, "")
        self.assertIn(detail, stderr)
        self.assertNotIn(PRIVATE_DETAIL, stderr)
        self.assertNotIn(self.credential, stderr)

    def test_checks_both_viewports_in_an_isolated_chrome_context(self) -> None:
        status, stdout, stderr = self.run_cli(ADDRESS)
        self.assertEqual((status, stderr), (0, ""))
        self.assertIn("passed", stdout)
        self.assertNotIn(self.credential, stdout)
        launch = self.playwright.chromium.launch.call_args.kwargs
        self.assertEqual((launch["channel"], launch["headless"]), ("chrome", True))
        self.assertGreaterEqual(launch["timeout"], 30_000)
        self.assertEqual(self.context.set_default_timeout.call_args.args, (5_000,))
        self.assertEqual(self.browser.new_context.call_args.kwargs["service_workers"], "block")
        self.assertEqual(
            [entry.args[0]["width"] for entry in self.page.set_viewport_size.call_args_list],
            [390, 1440],
        )
        before_search = (
            "/register/",
            "/register/confirm/",
            "/",
            "/overview/",
            "/roles/board/",
            "/accounts/",
            "/accounts/new/",
            "/rosters/",
            "/overview/",
            "/samples/",
            MEMBER_DETAIL,
        )
        after_search = (
            "/samples/",
            "/",
        )
        expected_paths: list[str] = []
        searches = list(self.member_search_terms)
        for match, no_match in zip(searches[::2], searches[1::2], strict=True):
            expected_paths.extend((*before_search, match, no_match, match, *after_search))
        self.assertEqual(len(searches), 4)
        self.assertEqual(
            self.roster_search_layouts, [(width, f"{ORIGIN}{ROSTER_LIST}") for width in (390, 1440)]
        )
        self.assertEqual(
            self.page.goto.call_args_list,
            [call(f"{ORIGIN}{path}", wait_until="load") for path in expected_paths],
        )
        self.assertEqual(
            [
                (width, url.removeprefix(ORIGIN))
                for width, url in self.layouts
                if url.removeprefix(ORIGIN) in NEW_PAGES
            ],
            [(width, path) for width in (390, 1440) for path in NEW_PAGES],
        )
        self.assertEqual(self.query.fill.call_args_list, [call("xyz"), call("Admin")] * 2)
        self.assertEqual(self.page.go_back.call_count, 2)
        self.menu.press.assert_called_once_with("Enter")
        self.assertEqual(self.accounts_link.press.call_args_list, [call("Enter")] * 2)
        self.assertGreater(self.layout.evaluate.call_count, 2)
        self.browser.close.assert_called_once_with()
        self.context.close.assert_called_once_with()
        self.register_route.fetch.assert_not_called()

    def enable_registration_fixture(self) -> str:
        self.register_link.count.return_value = 1
        self.register_path_response.status = 200
        return "--registration-enabled"

    def test_default_rejects_a_signup_link_or_an_open_route(self) -> None:
        self.register_link.count.return_value = 1
        self.assert_failure("registration link")
        self.register_link.count.return_value = 0
        self.register_path_response.status = 200
        self.assert_failure("HTTP 404")
        self.register_route.fetch.assert_not_called()

    def test_opt_in_submits_only_invalid_registration_at_both_widths(self) -> None:
        status, _, stderr = self.run_cli(ADDRESS, self.enable_registration_fixture())
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(self.registration_submissions, [(390, 0), (1440, 0)])
        self.assertEqual(self.register_button.press.call_args_list, [call("Enter")] * 2)
        self.assertEqual(self.register_route.fetch.call_count, 2)
        self.assertEqual(
            self.registration_error.wait_for.call_args_list, [call(state="visible")] * 2
        )

    def test_rejects_non_200_registration_post(self) -> None:
        self.register_route.fetch.return_value.status = 503
        self.assert_failure("POST did not return HTTP 200", self.enable_registration_fixture())
        self.login_route.fetch.assert_not_called()

    def test_requires_club_domain_in_registration_error(self) -> None:
        self.registration_error.inner_text.return_value = PRIVATE_DETAIL
        self.assert_failure("@music.example", self.enable_registration_fixture())
        self.login_route.fetch.assert_not_called()

    def test_refuses_bad_input_before_loading_browser(self) -> None:
        for args in ((), (f"https://example.invalid/{PRIVATE_DETAIL}",), (ADDRESS, "extra")):
            with self.subTest(args=args):
                status, stdout, stderr = self.run_cli(*args)
                self.assertNotEqual(status, 0)
                self.assertEqual(stdout, "")
                self.assertNotIn(PRIVATE_DETAIL, stderr)
        self.api.sync_playwright.assert_not_called()

    def test_requires_disposable_password_on_stdin(self) -> None:
        for stdin in ("", PRIVATE_DETAIL, f"{self.credential}\nextra"):
            with self.subTest(length=len(stdin)):
                status, stdout, stderr = self.run_cli(ADDRESS, stdin=stdin)
                self.assertEqual((status, stdout), (1, ""))
                self.assertIn("on stdin", stderr)
                self.assertNotIn(PRIVATE_DETAIL, stderr)
                self.assertNotIn(self.credential, stderr)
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
        self.page.goto.reset_mock()
        self.page.goto.side_effect = self.goto
        self.register_path_response.status = 503
        self.assert_failure("HTTP 404")
        self.assertEqual(self.page.goto.call_count, 1)
        self.register_path_response.status = 404
        self.page.goto.return_value.status = 503
        self.assert_failure("HTTP 200")
        self.page.goto.return_value = None
        self.assert_failure("HTTP 200")

    def test_missing_banner_or_mismatched_sample_fails(self) -> None:
        self.banner.is_visible.return_value = False
        self.assert_failure("DEV banner")
        self.page.set_viewport_size.reset_mock()
        self.banner.is_visible.return_value = True
        self.samples[1].inner_text.return_value = f"demo-2{PRIVATE_DETAIL}"
        self.assert_failure("sample")

    def test_rejects_mobile_and_desktop_overflow(self) -> None:
        self.layout.evaluate.return_value = False
        self.assert_failure("overflow at 390 px")
        self.assertEqual(self.page.goto.call_count, 3)
        self.layout.evaluate.side_effect = lambda _: (
            self.page.set_viewport_size.call_args.args[0]["width"] == 390
        )
        self.assert_failure("overflow at 1440 px")

    def test_rejects_roster_search_button_that_does_not_fit(self) -> None:
        self.roster_search_button.evaluate.return_value = False
        self.assert_failure("Roster search button 'Suchen' must fit on one line at 390 px")
        self.assertEqual(self.roster_search_layouts, [(390, f"{ORIGIN}{ROSTER_LIST}")])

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

        with patch(
            "tools.browser_smoke.check_page", side_effect=lambda *_, **__: self.handle(route)
        ):
            response.status = 200
            self.assertEqual(self.run_cli(ADDRESS)[0], 0)
            self.assertEqual(route.fulfill.call_args_list, [call(response=response)] * 2)
            self.assertEqual(route.fetch.call_args.kwargs["max_redirects"], 0)
            route.fulfill.reset_mock()
            response.status = 302
            self.assert_failure("redirect")
            route.fulfill.assert_not_called()
            route.abort.assert_called_once()

    def test_post_redirects_are_consumed_instead_of_fulfilled_as_redirects(self) -> None:
        self.assertEqual(self.run_cli(ADDRESS)[0], 0)
        for route, count in (
            (self.login_route, 2),
            (self.admission_route, 2),
            (self.member_search_route, 4),
            (self.logout_route, 2),
        ):
            self.assertEqual(
                route.fetch.call_args_list, [call(max_redirects=0, timeout=5000)] * count
            )
            self.assertEqual(route.fulfill.call_args_list, [call(status=200, body="")] * count)
            self.assertEqual(route.fetch.return_value.dispose.call_count, count)

    def test_redirect_landing_waits_for_exact_main_frame_post_navigation(self) -> None:
        pending_url: str | None = None
        committed_urls: list[str] = []

        def finish_response(path: str) -> None:
            nonlocal pending_url
            pending_url = f"{ORIGIN}{path}"

        @contextmanager
        def expect_event(event: str, *, predicate: Callable[[MagicMock], bool]) -> Iterator[None]:
            nonlocal pending_url
            self.assertEqual(event, "framenavigated")
            self.assertIsNone(pending_url)
            yield
            assert pending_url is not None
            self.assertFalse(predicate(MagicMock(url=pending_url)))
            self.page.main_frame.url = f"{pending_url}?unexpected=1"
            self.assertFalse(predicate(self.page.main_frame))
            self.page.main_frame.url = pending_url
            self.assertTrue(predicate(self.page.main_frame))
            committed_urls.append(pending_url)
            pending_url = None

        def goto(url: str, **kwargs: object) -> object:
            if pending_url is not None:
                raise BrowserError("POST navigation is still pending")
            return self.goto(url, **kwargs)

        self.page.expect_event.side_effect = expect_event
        self.page.goto.side_effect = goto
        self.login_route.fulfill.side_effect = lambda **_: finish_response("/")
        self.admission_route.fulfill.side_effect = lambda **_: finish_response(MEMBER_NEW)
        self.member_search_route.fulfill.side_effect = lambda **_: finish_response(MEMBER_LIST)
        self.logout_route.fulfill.side_effect = lambda **_: finish_response("/logout/")
        status, _, stderr = self.run_cli(ADDRESS)
        self.assertEqual((status, stderr), (0, ""))
        self.assertEqual(
            committed_urls,
            [f"{ORIGIN}{path}" for path in ("/", MEMBER_NEW, MEMBER_LIST, MEMBER_LIST, "/logout/")]
            * 2,
        )

    def test_checks_protected_overview_with_shared_cookies_after_each_logout(self) -> None:
        def get_overview(*args: object, **kwargs: object) -> MagicMock:
            self.assertEqual(
                self.context.request.get.call_count, self.logout_route.fulfill.call_count
            )
            return self.logged_out_response

        self.context.request.get.side_effect = get_overview
        self.assertEqual(self.run_cli(ADDRESS)[0], 0)
        self.assertEqual(
            self.context.request.get.call_args_list,
            [call(f"{ORIGIN}/overview/", max_redirects=0, timeout=TIMEOUT_MS)] * 2,
        )
        self.assertEqual(self.logged_out_response.dispose.call_args_list, [call()] * 2)

    def test_rejects_unexpected_logged_out_overview_response_and_disposes_it(self) -> None:
        for status, headers in (
            (200, {"location": "/?next=/overview/"}),
            (302, {}),
            (302, {"location": f"https://example.invalid/{PRIVATE_DETAIL}"}),
        ):
            with self.subTest(status=status, headers=headers):
                self.logged_out_response.status = status
                self.logged_out_response.headers = headers
                self.logged_out_response.dispose.reset_mock()
                self.login_button.evaluate.side_effect = ["plain", True, "outline"] * 2
                self.assert_failure("Protected overview did not redirect to login after logout")
                self.logged_out_response.dispose.assert_called_once_with()

    def test_rejects_near_miss_auth_redirects(self) -> None:
        for source, target, method, status, navigation, main_frame in (
            ("/", f"{ORIGIN}/overview/", "POST", 302, True, True),
            ("/", "//example.invalid/overview/", "POST", 302, True, True),
            ("/", "/overview/?x=1", "POST", 302, True, True),
            ("/?x=1", "/overview/", "POST", 302, True, True),
            ("/", "/overview/", "GET", 302, True, True),
            ("/", "/overview/", "POST", 303, True, True),
            ("/", "/overview/", "POST", 302, False, True),
            ("/", "/overview/", "POST", 302, True, False),
        ):
            with self.subTest(source=source, target=target, method=method, status=status):
                route = self.auth_route(source, target)
                route.request.method = method
                route.request.is_navigation_request.return_value = navigation
                route.request.frame = self.page.main_frame if main_frame else MagicMock()
                route.fetch.return_value.status = status
                self.login_route = route
                self.login_button.evaluate.side_effect = ["plain", True, "outline"]
                self.assert_failure("unexpected sandbox redirect")
                route.fulfill.assert_not_called()
                route.abort.assert_called_once_with()

    def test_blocks_redirect_on_the_fresh_auth_landing_get(self) -> None:
        route = self.auth_route("/overview/", f"https://example.invalid/{PRIVATE_DETAIL}")
        route.request.method = "GET"
        self.landing_route = route
        self.assert_failure("unexpected sandbox redirect")
        route.fetch.assert_called_once_with(max_redirects=0, timeout=5000)
        route.fulfill.assert_not_called()
        route.abort.assert_called_once_with()

    def test_auth_post_cannot_pass_without_a_redirect(self) -> None:
        self.login_route.fetch.return_value.status = 200
        self.assert_failure("expected sandbox POST redirect did not occur")
        self.assertEqual(
            self.page.goto.call_args_list,
            [
                call(f"{ORIGIN}{path}", wait_until="load")
                for path in ("/register/", "/register/confirm/", "/")
            ],
        )

    def test_rejects_focus_without_a_visible_style_change(self) -> None:
        self.login_button.evaluate.side_effect = ["plain", True, "plain"]
        self.assert_failure("keyboard focus")
        self.login_route.fetch.assert_not_called()

    def test_rejects_lost_filter_after_back(self) -> None:
        self.query.input_value.return_value = ""
        self.assert_failure("restore the role filter")
        self.logout_route.fetch.assert_not_called()

    def test_returns_to_member_list_by_keyboard_after_admission_and_search(self) -> None:
        self.assertEqual(self.run_cli(ADDRESS)[0], 0)
        matches = list(self.member_search_terms)[::2]
        for width, match in zip((390, 1440), matches, strict=True):
            detail = f"{ORIGIN}{MEMBER_DETAIL}?{match.partition('?')[2]}"
            for url in (f"{ORIGIN}{MEMBER_DETAIL}", detail):
                self.assertEqual(
                    [key for w, source, key in self.keys if w == width and source == url][-2:],
                    ["Tab", "Enter"],
                )
        self.member_back_link.press.assert_not_called()

    def test_rejects_member_return_without_result_focus(self) -> None:
        self.member_result_focused = False
        self.assert_failure("did not focus the member result")

    def test_rejects_member_return_that_drops_the_search_query(self) -> None:
        self.member_back_link.get_attribute.side_effect = lambda _: f"{MEMBER_LIST}{MEMBER_ANCHOR}"
        self.assert_failure("did not preserve the list target and member anchor")

    def test_rejects_member_return_with_result_outside_viewport(self) -> None:
        self.member_result_in_view = False
        self.assert_failure("outside the viewport")

    def test_tabs_to_logout_and_activates_it_on_both_viewports(self) -> None:
        self.assertEqual(self.run_cli(ADDRESS)[0], 0)
        for width, expected in (
            (390, ["Tab", "Tab", "Enter", *["Tab"] * 6, "Enter"]),
            (1440, [*["Tab"] * 7, "Enter"]),
        ):
            self.assertEqual(
                [key for w, url, key in self.keys if w == width and url == f"{ORIGIN}/samples/"][
                    -len(expected) :
                ],
                expected,
            )
        self.logout.press.assert_not_called()
        self.assertEqual(self.logout_route.fetch.call_count, 2)

    def test_rejects_registration_link_out_of_tab_order(self) -> None:
        self.register_link.evaluate.side_effect = None
        self.register_link.evaluate.return_value = False
        self.assert_failure("Tab did not reach Registrieren", self.enable_registration_fixture())
        self.login_route.fetch.assert_not_called()

    def test_rejects_missing_new_page_heading(self) -> None:
        for path, heading in NEW_PAGES.items():
            with self.subTest(path=path):
                self.login_button.evaluate.side_effect = ["plain", True, "outline"]
                self.new_heading.is_visible.side_effect = lambda blocked=path: (
                    self.page.url != f"{ORIGIN}{blocked}"
                )
                self.assert_failure(heading)

    def test_rejects_wrong_new_link_targets(self) -> None:
        for label, link in (
            ("Verträge", self.contracts_link),
            ("Konten", self.accounts_link),
            ("Runde Geburtstage", self.birthdays_link),
            ("Abteilungslisten", self.rosters_link),
            ("Registrieren", self.register_link),
        ):
            with self.subTest(label=label), patch.object(link, "get_attribute", return_value="/"):
                self.login_button.evaluate.side_effect = ["plain", True, "outline"]
                args = (self.enable_registration_fixture(),) if link is self.register_link else ()
                self.assert_failure("wrong target", *args)

    def test_rejects_birthdays_link_out_of_tab_order(self) -> None:
        self.nav_order.remove(self.birthdays_link)
        self.assert_failure("Tab did not reach Runde Geburtstage")
        self.logout_route.fetch.assert_not_called()

    def test_rejects_logout_not_reachable_by_tab(self) -> None:
        self.logout.evaluate.side_effect = None
        self.logout.evaluate.return_value = False
        self.assert_failure("Tab did not reach Abmelden")
        self.logout_route.fetch.assert_not_called()

    def test_rejects_contracts_link_out_of_tab_order(self) -> None:
        self.contracts_link.evaluate.side_effect = None
        self.contracts_link.evaluate.return_value = False
        self.assert_failure("Tab did not reach Verträge")
        self.logout_route.fetch.assert_not_called()

    def test_foreign_role_error_returns_to_overview_by_keyboard(self) -> None:
        self.assertEqual(self.run_cli(ADDRESS)[0], 0)
        board_url = f"{ORIGIN}/roles/board/"
        for width in (390, 1440):
            self.assertEqual(
                [key for w, url, key in self.keys if w == width and url == board_url],
                ["Tab", "Tab", "Enter"],
            )
        self.home_link.press.assert_not_called()

    def test_rejects_foreign_role_served_with_http_200(self) -> None:
        self.not_found.status = 200
        self.assert_failure("HTTP 404")

    def test_rejects_missing_foreign_role_error_heading(self) -> None:
        self.error_heading.is_visible.return_value = False
        self.assert_failure("Nicht gefunden")

    def test_rejects_wrong_foreign_role_return_link_target(self) -> None:
        self.home_link.get_attribute.return_value = "/"
        self.assert_failure("wrong target")
