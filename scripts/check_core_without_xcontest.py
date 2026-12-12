"""Verify the core install works with the `xcontest` extra absent.

`requests` is an extra, not a dependency, and `pyxctsk.xcontest` is written for
its absence: the module imports, and only constructing a client needs the
extra. This is `check_core_without_qr.py`'s check for the other extra.

Run this inside a venv holding `pyxctsk` and nothing else:

    uv venv /tmp/core && VIRTUAL_ENV=/tmp/core uv pip install .
    /tmp/core/bin/python scripts/check_core_without_xcontest.py

It exits non-zero if the extra turns out to be installed after all (the check
would prove nothing), or if anything but the client needs it.
"""

import sys

failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"✅ {name}")
    else:
        print(f"❌ {name}{f': {detail}' if detail else ''}")
        failures.append(name)


# The extra must genuinely be absent, or nothing below means anything.
try:
    import requests  # noqa: F401
except ImportError:
    print("✅ the `xcontest` extra is absent, as this check requires")
else:
    print("❌ requests is installed: run this in a venv without the `xcontest` extra")
    sys.exit(1)

import pyxctsk  # noqa: E402

check("import pyxctsk", True)
check("the front door does not load the client", "pyxctsk.xcontest" not in sys.modules)

from pyxctsk import xcontest  # noqa: E402

check("import pyxctsk.xcontest", True)
check("the client reports itself unsupported", not xcontest.XCONTEST_SUPPORT)

TASK = (
    '{"taskType":"CLASSIC","version":1,"turnpoints":['
    '{"radius":400,"waypoint":{"name":"A","lat":47.0,"lon":8.0,"altSmoothed":500}},'
    '{"radius":1000,"waypoint":{"name":"B","lat":47.1,"lon":8.2,"altSmoothed":900}}]}'
)

# The values a client returns are plain data: code holding one (a cache, a
# test) needs no extra to read it.
downloaded = xcontest.DownloadedTask(payload=TASK)
check("read a downloaded task", len(downloaded.parse().turnpoints) == 2)

# The one path that does need the extra must say so, and name the right one.
try:
    xcontest.XContestClient()
except xcontest.MissingXContestSupportError as exc:
    check("opening a client names the extra", "pyxctsk[xcontest]" in str(exc), str(exc))
    check("and is a library error", isinstance(exc, pyxctsk.pyXCTSKError))
else:
    check("opening a client names the extra", False, "no error raised")

print()
if failures:
    print(
        f"❌ {len(failures)} path(s) need the `xcontest` extra: {', '.join(failures)}"
    )
    sys.exit(1)
print("✅ the core install is complete without the `xcontest` extra")
