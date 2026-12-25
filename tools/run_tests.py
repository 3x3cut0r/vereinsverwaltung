"""Run the repository unit tests and reject incomplete results."""

import sys
import unittest


def main() -> int:
    suite = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.testsRun == 0:
        print("No tests ran.", file=sys.stderr)
        return 1
    if result.skipped or result.expectedFailures:
        print("Skips and expected failures are not allowed.", file=sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
