"""The client for XContest's task service, against saved responses.

Nothing here reaches ``tools.xcontest.org``: ``tests/xcontest_service.py``
answers on the loopback interface with what ``tests/data/xcontest/`` holds, and
each test asserts on the request the client made as well as on what it
returned.
"""

import ast
import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import pytest

from pyxctsk import parse_task, pyXCTSKError, xcontest
from pyxctsk.xcontest import (
    XCONTEST_SUPPORT,
    DownloadedTask,
    MissingXContestSupportError,
    TaskNotFoundError,
    UploadedTask,
    XContestClient,
    XContestError,
)
from tests.builders import three_turnpoint_task
from tests.corpus import reference_task
from tests.import_scan import SRC, modules, rel_path, target_module
from tests.xcontest_service import FakeTaskService, SavedResponse, fake_task_service

needs_the_extra = pytest.mark.skipif(
    not XCONTEST_SUPPORT, reason="the xcontest extra is not installed"
)

BUSY = SavedResponse(503, body=b"busy")

#: The code and hash the service gave the reference task ``task_bevo`` when it
#: was uploaded to record ``tests/data/xcontest/``.
CODE = "sobo"
HASH = "a17df735a5b61b74"


@pytest.fixture
def service() -> Iterator[FakeTaskService]:
    """The stand-in for the task service."""
    with fake_task_service() as running:
        yield running


@pytest.fixture
def client(service: FakeTaskService) -> Iterator[XContestClient]:
    """A client of the stand-in that asks once, so no test waits on a retry."""
    with XContestClient(base_url=service.base_url, retries=0) as connected:
        yield connected


@needs_the_extra
class TestDownloadingATask:
    """A task comes back as the service sent it, and reads as a task."""

    def test_the_full_format_arrives_as_sent(self, service, client):
        """The payload is the body, and the request names the code."""
        saved = SavedResponse.load("download_full_format")
        service.answers(saved)

        downloaded = client.download_task(CODE)

        assert downloaded.payload == saved.text
        assert [(r.method, r.path) for r in service.requests] == [
            ("GET", f"/api/xctsk/load/{CODE}")
        ]

    def test_it_parses_to_the_task(self, service, client):
        """What `parse` returns is the task the corpus holds under that code."""
        service.answers(SavedResponse.load("download_full_format"))

        task = client.download_task(CODE).parse()

        assert task == reference_task("task_bevo").task

    def test_the_headers_travel_with_it(self, service, client):
        """Who uploaded it, when, and the two names it goes by."""
        service.answers(SavedResponse.load("download_full_format"))

        downloaded = client.download_task(CODE)

        assert downloaded.author == "pyxctsk tests"
        assert downloaded.last_modified == "Sat, 12 Dec 2026 13:15:19 GMT"
        assert downloaded.task_code == CODE
        assert downloaded.task_hash == HASH

    def test_headers_the_service_left_out_are_none(self, service, client):
        """An expired code sends no `Task-Code`; no header is ever required."""
        service.answers(SavedResponse(200, body=b"{}"))

        assert client.download_task(CODE) == DownloadedTask(payload="{}")

    def test_the_qr_format_is_its_own_endpoint(self, service, client):
        """`qr_format` asks `loadV2`, and its payload parses like a QR string."""
        service.answers(SavedResponse.load("download_qr_format"))

        task = client.download_task(CODE, qr_format=True).parse()

        assert service.requests[0].path == f"/api/xctsk/loadV2/{CODE}"
        assert task == parse_task(reference_task("task_bevo").qr_string)

    def test_an_unknown_code_is_task_not_found(self, service, client):
        """The 404 the service really sends, as the error a caller names."""
        service.answers(SavedResponse.load("not_found"))

        with pytest.raises(TaskNotFoundError) as raised:
            client.download_task("zzzz")

        assert raised.value.task_code == "zzzz"
        assert raised.value.status_code == 404
        assert raised.value.body == "Not found"
        assert isinstance(raised.value, XContestError)

    def test_a_code_stays_one_path_segment(self, service, client):
        """A code is quoted, so text from a web form cannot name another path."""
        service.answers(SavedResponse.load("not_found"))

        with pytest.raises(TaskNotFoundError):
            client.download_task("a/b?c")

        assert service.requests[0].path == "/api/xctsk/load/a%2Fb%3Fc"

    def test_a_body_naming_no_charset_is_read_as_utf8(self, service, client):
        """The format is UTF-8; requests guessed CP949 for this body.

        `application/xctsk` with no charset is what the service really sends
        (`download_full_format.txt`).
        """
        body = '{"n":"aüb","d":"üüü"}'
        headers = (("Content-Type", "application/xctsk"),)
        service.answers(SavedResponse(200, headers, body.encode("utf-8")))

        assert client.download_task(CODE).payload == body


@needs_the_extra
class TestUploadingATask:
    """A task is stored, and the answer is the code it is stored under."""

    def test_a_task_is_sent_as_its_json(self, service, client):
        """The body is `Task.to_json()`, posted as JSON with the author."""
        service.answers(SavedResponse.load("upload"))
        task = three_turnpoint_task()

        uploaded = client.upload_task(task, author="A Pilot")

        assert uploaded == UploadedTask(CODE, HASH)
        (request,) = service.requests
        assert (request.method, request.path) == ("POST", "/api/xctsk/save")
        assert request.body == task.to_json().encode("utf-8")
        assert request.headers["Content-Type"] == "application/json"
        assert request.headers["Author"] == "A Pilot"

    def test_a_string_is_sent_untouched(self, service, client):
        """A file's text reaches the service byte for byte, unread."""
        service.answers(SavedResponse.load("upload"))
        text = '{ "taskType" :"CLASSIC",\n  "name": "Café" }'

        client.upload_task(text)

        (request,) = service.requests
        assert request.body == text.encode("utf-8")
        assert "Author" not in request.headers

    def test_a_non_ascii_author_is_refused_unsent(self, service, client):
        """The service takes ASCII only, so nothing is sent."""
        with pytest.raises(XContestError) as raised:
            client.upload_task("{}", author="Jörg")

        assert raised.value.status_code is None
        assert service.requests == []

    def test_a_refusal_carries_its_status_and_body(self, service, client):
        """The service validates a task; what it says is on the error."""
        service.answers(SavedResponse.load("upload_refused"))

        with pytest.raises(XContestError) as raised:
            client.upload_task('{"taskType":"CLASSIC"}')

        assert raised.value.status_code == 400
        assert raised.value.body == 'Error in $: key "version" not found'
        assert not isinstance(raised.value, TaskNotFoundError)

    @pytest.mark.parametrize(
        "body",
        [b"12345", b'{"taskHash": "a17df735a5b61b74"}', b'{"taskCode": 7}', b"<html>"],
    )
    def test_an_answer_without_a_code_is_an_error(self, service, client, body):
        """A 200 that names no task code has stored nothing a caller can use."""
        service.answers(SavedResponse(200, body=body))

        with pytest.raises(XContestError) as raised:
            client.upload_task("{}")

        assert raised.value.status_code == 200
        assert raised.value.body == body.decode()


@needs_the_extra
class TestTheQRCodeAndTheTaskPage:
    """The two answers that are documents rather than tasks."""

    def test_the_qr_code_comes_back_as_svg(self, service, client):
        """The task is posted to `/qr` and the SVG returned as text."""
        saved = SavedResponse.load("qr_code")
        service.answers(saved)
        task = three_turnpoint_task()

        svg = client.qr_code_svg(task)

        assert svg == saved.text
        (request,) = service.requests
        assert (request.method, request.path) == ("POST", "/api/xctsk/qr")
        assert request.body == task.to_json().encode("utf-8")

    def test_the_task_page_is_downloaded(self, service, client):
        """The page is asked for by code, at the URL `task_page_url` gives."""
        saved = SavedResponse.load("task_page")
        service.answers(saved)

        html = client.download_task_page(CODE)

        assert html == saved.text
        assert service.requests[0].path == f"/xctsk/load?taskCode={CODE}"
        assert client.task_page_url(CODE) == (
            f"{service.base_url}/xctsk/load?taskCode={CODE}"
        )

    def test_the_real_service_is_the_default(self):
        """Without a `base_url` the client addresses tools.xcontest.org."""
        with XContestClient() as real:
            url = real.task_page_url(CODE)

        assert url == f"https://tools.xcontest.org/xctsk/load?taskCode={CODE}"

    def test_a_page_for_an_unknown_code_is_task_not_found(self, service, client):
        """The page answers an unknown code as the download does, with a 404."""
        service.answers(SavedResponse.load("task_page_not_found"))

        with pytest.raises(TaskNotFoundError):
            client.download_task_page("zzzz")


@needs_the_extra
class TestAskingAgain:
    """A busy service is retried; any other failure is reported once."""

    def test_a_busy_service_is_asked_again(self, service):
        """A 503 followed by an answer is an answer."""
        saved = SavedResponse.load("download_full_format")
        service.answers(BUSY, saved)

        with XContestClient(base_url=service.base_url, retries=1) as client:
            downloaded = client.download_task(CODE)

        assert downloaded.payload == saved.text
        assert len(service.requests) == 2

    def test_the_last_refusal_is_the_error(self, service):
        """Out of retries, the error names the status the service gave."""
        service.answers(BUSY)

        with XContestClient(base_url=service.base_url, retries=1) as client:
            with pytest.raises(XContestError) as raised:
                client.download_task(CODE)

        assert raised.value.status_code == 503
        assert len(service.requests) == 2

    def test_retry_after_is_not_waited_for(self, service):
        """A busy answer asking for an hour's wait is retried at once.

        urllib3 sleeps for whatever `Retry-After` says, with no cap, so one
        such answer would block the caller for `retries` hours.
        """
        service.answers(
            SavedResponse(503, (("Retry-After", "3600"),), b"busy"),
            SavedResponse.load("download_full_format"),
        )

        started = time.monotonic()
        with XContestClient(base_url=service.base_url, retries=1) as client:
            client.download_task(CODE)

        assert time.monotonic() - started < 5
        assert len(service.requests) == 2

    def test_a_final_refusal_is_not_asked_again(self, service):
        """A 404 will not change by asking, so it is asked once."""
        service.answers(SavedResponse.load("not_found"))

        with XContestClient(base_url=service.base_url, retries=3) as client:
            with pytest.raises(TaskNotFoundError):
                client.download_task("zzzz")

        assert len(service.requests) == 1

    def test_an_unreachable_service_has_no_status(self):
        """No answer at all is the same error type, with `status_code` None."""
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            port = unused.getsockname()[1]

        with XContestClient(base_url=f"http://127.0.0.1:{port}", retries=0) as client:
            with pytest.raises(XContestError) as raised:
                client.download_task(CODE)

        assert raised.value.status_code is None
        assert raised.value.__cause__ is not None


class TestTheExtraIsOptional:
    """The client is the only thing that needs `requests`, and says so."""

    def test_a_client_without_requests_names_the_extra(self, monkeypatch):
        """The error is the instruction: which extra to install."""
        monkeypatch.setattr(xcontest, "XCONTEST_SUPPORT", False)

        with pytest.raises(MissingXContestSupportError) as raised:
            XContestClient()

        assert "pyxctsk[xcontest]" in str(raised.value)

    def test_the_errors_are_library_errors(self):
        """One `except pyXCTSKError` catches them; the missing one is also an ImportError."""
        assert issubclass(XContestError, pyXCTSKError)
        assert issubclass(TaskNotFoundError, XContestError)
        assert issubclass(MissingXContestSupportError, pyXCTSKError)
        assert issubclass(MissingXContestSupportError, ImportError)

    def test_importing_pyxctsk_loads_no_http_stack(self):
        """The front door imports neither the client nor `requests`."""
        loaded = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, pyxctsk; "
                "print([m for m in ('requests', 'pyxctsk.xcontest') "
                "if m in sys.modules])",
            ],
            capture_output=True,
            text=True,
            check=True,
        )

        assert loaded.stdout.strip() == "[]"


def _imports_the_client(node: ast.AST, path) -> bool:
    """Whether an import statement in a pyxctsk module names `pyxctsk.xcontest`."""
    if isinstance(node, ast.Import):
        return any(
            alias.name == "pyxctsk.xcontest"
            or alias.name.startswith("pyxctsk.xcontest.")
            for alias in node.names
        )
    if not isinstance(node, ast.ImportFrom):
        return False
    if node.level == 0:
        base = node.module or ""
        prefix = "pyxctsk."
    else:
        base = target_module(node, path) or ""
        prefix = ""
    named = [
        base,
        *(f"{base}.{alias.name}" if base else alias.name for alias in node.names),
    ]
    return any(name.removeprefix(prefix) == "xcontest" for name in named if name)


class TestNothingInThePackageImportsTheClient:
    """AGENTS.md: `xcontest.py` is the only module that opens a connection.

    The layering tests let a top-level module import anything, and `import
    pyxctsk` reaches neither `cli.py` nor a function body, so neither would
    notice `cli.py` or a deferred import in `parser.py` loading the client.
    """

    def test_no_module_imports_it(self):
        """At import time, in a function body or under TYPE_CHECKING alike."""
        found = [
            f"{rel_path(path)}:{node.lineno}"
            for path in modules()
            if path.name != "xcontest.py"
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, (ast.Import, ast.ImportFrom))
            and _imports_the_client(node, path)
        ]

        assert found == []

    @pytest.mark.parametrize(
        "source",
        [
            "from .xcontest import XContestClient",
            "from . import xcontest",
            "import pyxctsk.xcontest",
            "from pyxctsk import xcontest",
            "from pyxctsk.xcontest import XContestClient",
            "def f():\n    from .xcontest import XContestClient",
        ],
    )
    def test_every_spelling_is_caught(self, source):
        """The scan sees the import however it is written."""
        tree = ast.parse(source)

        assert any(_imports_the_client(n, SRC / "cli.py") for n in ast.walk(tree))

    def test_other_imports_are_not(self):
        """A sibling module, or the client's own name elsewhere, is not the client."""
        tree = ast.parse("from .parser import parse_task\nimport xcontest_batch")

        assert not any(_imports_the_client(n, SRC / "cli.py") for n in ast.walk(tree))
