"""A stand-in for XContest's task service that replays saved responses.

The tests of ``pyxctsk.xcontest`` never call ``tools.xcontest.org``. They talk
to this instead: a real HTTP server on the loopback interface, so the client's
whole stack runs (``requests``, its retries, its decoding), and what it answers
is a response saved under ``tests/data/xcontest/``.

The server knows no endpoints. A test queues the answers and then asserts on
the requests the client actually made, which is where the endpoints are
checked.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from tests.paths import XCONTEST_RESPONSES_DIR


@dataclass(frozen=True)
class SavedResponse:
    """One answer of the service: a status, its headers and a body."""

    status: int
    headers: tuple[tuple[str, str], ...] = ()
    body: bytes = b""

    @classmethod
    def load(cls, name: str) -> "SavedResponse":
        """Read a saved response by its file's stem.

        Args:
            name: The stem of a file in ``tests/data/xcontest/``.

        Returns:
            The response the file holds.
        """
        raw = (XCONTEST_RESPONSES_DIR / f"{name}.txt").read_bytes()
        head, _, body = raw.partition(b"\n\n")
        status_line, *header_lines = head.decode("ascii").split("\n")
        headers = tuple(
            (key.strip(), value.strip())
            for key, _, value in (line.partition(":") for line in header_lines)
        )
        return cls(
            status=int(status_line.split()[1]),
            headers=headers,
            body=body.removesuffix(b"\n"),
        )

    @property
    def text(self) -> str:
        """The body as text."""
        return self.body.decode("utf-8")


@dataclass(frozen=True)
class ReceivedRequest:
    """One request the client made."""

    method: str
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class FakeTaskService:
    """The stand-in: what it will answer, and what it was asked.

    Attributes:
        base_url: Where it listens; hand it to ``XContestClient``.
        requests: Every request received, in order.
    """

    base_url: str
    requests: list[ReceivedRequest] = field(default_factory=list)
    _answers: list[SavedResponse] = field(default_factory=list)

    def answers(self, *responses: SavedResponse) -> None:
        """Queue the answers to the next requests; the last one repeats."""
        self._answers = list(responses)

    def next_answer(self) -> SavedResponse:
        """Take the answer to the request being handled."""
        if len(self._answers) > 1:
            return self._answers.pop(0)
        return self._answers[0]


def _handler(service: FakeTaskService) -> type[BaseHTTPRequestHandler]:
    """Build the request handler that records into and answers from a service."""

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            service.requests.append(
                ReceivedRequest(
                    method=self.command,
                    path=self.path,
                    headers=dict(self.headers.items()),
                    body=self.rfile.read(length),
                )
            )
            response = service.next_answer()
            self.send_response_only(response.status)
            for key, value in response.headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(response.body)))
            self.end_headers()
            self.wfile.write(response.body)

        do_GET = _answer
        do_POST = _answer

        def log_message(self, format: str, *args: object) -> None:
            """Keep the test output quiet."""

    return Handler


@contextmanager
def fake_task_service() -> Iterator[FakeTaskService]:
    """Run the stand-in on a free loopback port for the length of a test."""
    service = FakeTaskService(base_url="")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(service))
    service.base_url = f"http://127.0.0.1:{server.server_port}"
    # Polled often: `shutdown` waits out one interval, on every test's teardown.
    thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield service
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
