"""Exercise the test runner with synthetic suites, without pytest or Django."""

import io
import runpy
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch


class RunTestsTests(unittest.TestCase):
    def run_suite(self, expected_status: int, *cases: unittest.TestCase) -> str:
        output = io.StringIO()
        with (
            patch.object(
                unittest.defaultTestLoader, "discover", return_value=unittest.TestSuite(cases)
            ) as discover,
            redirect_stderr(output),
            self.assertRaises(SystemExit) as exit_context,
        ):
            runpy.run_module("tools.run_tests", run_name="__main__")
        discover.assert_called_once_with("tests")
        self.assertEqual(exit_context.exception.code, expected_status)
        return output.getvalue()

    def test_accepts_passing_suite(self) -> None:
        self.run_suite(0, unittest.FunctionTestCase(lambda: None))

    def test_rejects_empty_suite(self) -> None:
        self.assertIn("No tests ran", self.run_suite(1))

    def test_rejects_skip_even_with_passing_test(self) -> None:
        def skipped() -> None:
            raise unittest.SkipTest("synthetic skip")

        output = self.run_suite(
            1, unittest.FunctionTestCase(lambda: None), unittest.FunctionTestCase(skipped)
        )
        self.assertIn("skipped=1", output)

    def test_rejects_expected_failure_only_suite(self) -> None:
        class ExpectedFailure(unittest.TestCase):
            @unittest.expectedFailure
            def test_probe(self) -> None:
                self.fail("synthetic expected failure")

        self.assertIn("expected failures=1", self.run_suite(1, ExpectedFailure("test_probe")))

    def test_rejects_failure(self) -> None:
        case = unittest.FunctionTestCase(lambda: self.fail("synthetic failure"))
        self.assertIn("failures=1", self.run_suite(1, case))

    def test_rejects_error(self) -> None:
        def broken() -> None:
            raise RuntimeError("synthetic error")

        self.assertIn("errors=1", self.run_suite(1, unittest.FunctionTestCase(broken)))
