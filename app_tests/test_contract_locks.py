"""Exercise demo table locks against concurrent PostgreSQL writers."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from threading import Event
from time import monotonic

import pytest
from django.db import connection, transaction
from django.db.backends.utils import CursorWrapper
from psycopg.errors import LockNotAvailable

from sandbox.demo_operations import DemoError, _lock_data

pytestmark = pytest.mark.django_db(transaction=True)


@contextmanager
def _hold_contract_lock() -> Iterator[CursorWrapper]:
    with closing(connection.copy()) as blocker, blocker.cursor() as cursor:
        cursor.execute("BEGIN")
        cursor.execute("SET LOCAL statement_timeout = '5s'")
        cursor.execute("LOCK TABLE club_contract IN ROW EXCLUSIVE MODE")
        yield cursor


def test_lock_data_waits_for_contract_writer_to_release() -> None:
    locked, stop = Event(), Event()

    def release_when_blocking(waiter_pid: int) -> bool:
        with _hold_contract_lock() as cursor:
            locked.set()
            while not stop.is_set():
                cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [waiter_pid])
                if cursor.fetchone()[0]:
                    return True
                stop.wait(0.01)
            return False

    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("SET LOCAL statement_timeout = '5s'")
        cursor.execute("SELECT pg_backend_pid()")
        release = executor.submit(release_when_blocking, cursor.fetchone()[0])
        try:
            assert locked.wait(6), "Concurrent writer did not acquire the contract lock"
            _lock_data()
        finally:
            stop.set()
        assert release.result(), "Demo lock did not wait for the concurrent writer"


def test_lock_data_times_out_while_contract_writer_holds_lock() -> None:
    with _hold_contract_lock():
        with pytest.raises(DemoError, match="Daten werden gerade bearbeitet") as error:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout = '5s'")
                cursor.execute("SET LOCAL lock_timeout = '250ms'")
                started = monotonic()
                try:
                    _lock_data()
                finally:
                    elapsed = monotonic() - started
        cause = error.value.__cause__
        assert cause is not None and isinstance(cause.__cause__, LockNotAvailable)
        # PostgreSQL uses the same SQLSTATE for NOWAIT and lock_timeout.
        assert elapsed >= 0.25, "Demo lock failed before lock_timeout"
