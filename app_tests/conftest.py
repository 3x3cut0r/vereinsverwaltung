"""Reject skipped and xfailed tests in the application suite."""

import pytest


class _RequirePassingTests:
    saw_skip = False

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        self.saw_skip |= report.skipped

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # Pytest reports expected failures as skipped outcomes too.
        self.saw_skip |= report.skipped

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if exitstatus == pytest.ExitCode.OK and self.saw_skip:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(_RequirePassingTests())
