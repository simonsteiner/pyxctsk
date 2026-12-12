"""The client for XContest's task service, where a task is kept under a code.

The service at ``tools.xcontest.org`` is how XCTrack shares a task without a
QR code: one pilot uploads it and reads out a short task code, the others load
it by that code. :class:`XContestClient` makes one request per call: upload a
task, download one by its code, ask for its QR code, fetch its page.

It is an optional feature, the ``xcontest`` extra, which installs ``requests``.
Nothing else in pyxctsk imports this module, the front door included, so a
program that never talks to the service never loads an HTTP stack; import it by
name::

    from pyxctsk.xcontest import XContestClient

    with XContestClient() as client:
        task = client.download_task("waku").parse()

Every failed request is an :class:`~pyxctsk.exceptions.XContestError`, so a
caller needs no ``requests`` import of its own to catch one.

The endpoints are the ones the service documents at
https://tools.xcontest.org/xctsk/.
"""

from dataclasses import dataclass
from types import TracebackType
from urllib.parse import quote

from .exceptions import (
    XCONTEST_EXTRA_INSTALL,
    MissingXContestSupportError,
    TaskNotFoundError,
    XContestError,
)
from .model.task import Task
from .parser import parse_task

# The optional dependency, guarded as ``qrcode/image.py`` guards its own. When
# it is missing the names stay unbound: constructing a client is the only way
# to the code that uses them, and it raises first.
try:
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

    XCONTEST_SUPPORT = True
except ImportError:
    XCONTEST_SUPPORT = False

__all__ = [
    "DownloadedTask",
    "MissingXContestSupportError",
    "TaskNotFoundError",
    "UploadedTask",
    "XCONTEST_SUPPORT",
    "XCONTEST_TOOLS_URL",
    "XContestClient",
    "XContestError",
]

#: Where the service lives.
XCONTEST_TOOLS_URL = "https://tools.xcontest.org"

#: The answers worth asking again for: the service is busy or briefly broken.
RETRIED_STATUSES = (429, 500, 502, 503, 504)

_JSON = {"Content-Type": "application/json"}


@dataclass(frozen=True)
class UploadedTask:
    """What the service answers when it has stored a task.

    Attributes:
        task_code: The short code to load the task by. The service keeps it
            for one month.
        task_hash: The permanent name of the same task, which loads it
            wherever a code does. ``None`` if the service sent none.
    """

    task_code: str
    task_hash: str | None = None


@dataclass(frozen=True)
class DownloadedTask:
    """A task as the service sent it, with what its headers say about it.

    Attributes:
        payload: The body, unparsed: the full format, or the QR format's JSON
            when that was asked for.
        author: Who uploaded it, if they said.
        last_modified: When it was uploaded, as the HTTP date the service
            sent.
        task_code: The task's code while it still has one; ``None`` once the
            code has expired and only the hash loads it.
        task_hash: The task's permanent name.
    """

    payload: str
    author: str | None = None
    last_modified: str | None = None
    task_code: str | None = None
    task_hash: str | None = None

    def parse(self) -> Task:
        """Read the payload as a task, whichever format it is in.

        Returns:
            The task, through :func:`~pyxctsk.parse_task`.

        Raises:
            InvalidFormatError: If the service sent something that is not a
                task.
        """
        return parse_task(self.payload)


def _payload(task: Task | str) -> bytes:
    """The bytes to send for a task: its JSON, or the text exactly as given."""
    return (task.to_json() if isinstance(task, Task) else task).encode("utf-8")


class XContestClient:
    """One connection to XContest's task service.

    Each method makes one request and returns its answer or raises
    :class:`~pyxctsk.exceptions.XContestError`. A request the service answers
    with one of :data:`RETRIED_STATUSES`, or does not answer, is sent again up
    to ``retries`` times, waiting longer each time; if the last answer is still
    a refusal, that is the error, with its status. A ``Retry-After`` header is
    not obeyed, so a call takes at most ``retries + 1`` timeouts plus the
    backoff between them (1, 2, 4 seconds and so on).

    The client holds a connection pool. Close it with :meth:`close`, or use it
    as a context manager.

    Attributes:
        base_url: The service's address, without a trailing slash.
        timeout: Seconds to wait for each answer.
    """

    def __init__(
        self,
        *,
        base_url: str = XCONTEST_TOOLS_URL,
        timeout: float = 30,
        retries: int = 3,
    ):
        """Open a client.

        Args:
            base_url: The service's address. The default is the real one.
            timeout: Seconds to wait for each answer.
            retries: How many times to send a request again.

        Raises:
            MissingXContestSupportError: If the ``xcontest`` extra is not
                installed.
        """
        if not XCONTEST_SUPPORT:
            raise MissingXContestSupportError(
                "the task service client requires 'requests' "
                f"(pip install '{XCONTEST_EXTRA_INSTALL}')"
            )
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = requests.Session()
        adapter = HTTPAdapter(
            max_retries=Retry(
                total=retries,
                status_forcelist=RETRIED_STATUSES,
                allowed_methods=["GET", "POST"],
                backoff_factor=1,
                # urllib3 sleeps for whatever Retry-After says, with no cap, so
                # one busy answer could block a caller for hours.
                respect_retry_after_header=False,
                # The last refusal comes back as an answer, so the error names
                # its status instead of urllib3's "too many 503 responses".
                raise_on_status=False,
            )
        )
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    def close(self) -> None:
        """Close the connection pool."""
        self._session.close()

    def __enter__(self) -> "XContestClient":
        """Use the client as a context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the connection pool on the way out."""
        self.close()

    def upload_task(self, task: Task | str, author: str | None = None) -> UploadedTask:
        """Store a task with the service.

        Args:
            task: The task. A :class:`~pyxctsk.Task` is written as its JSON; a
                string is sent exactly as it is, for a file that should reach
                the service unread.
            author: Who is uploading it, recorded with the task. ASCII only.

        Returns:
            The code and hash the task is stored under.

        Raises:
            XContestError: If the service was not reached, refused the task
                (it validates what it is sent) or answered without a code.
        """
        headers = dict(_JSON)
        if author:
            if not author.isascii():
                raise XContestError(f"the author must be ASCII, not {author!r}")
            headers["Author"] = author
        response = self._request(
            "POST",
            "/api/xctsk/save",
            "uploading the task",
            data=_payload(task),
            headers=headers,
        )
        try:
            answer = response.json()
        except ValueError:  # not JSON at all
            answer = None
        code = answer.get("taskCode") if isinstance(answer, dict) else None
        if not isinstance(code, str) or not code:
            raise XContestError(
                f"uploading the task: no task code in the answer: {response.text}",
                response.status_code,
                response.text,
            )
        task_hash = answer.get("taskHash")
        return UploadedTask(code, task_hash if isinstance(task_hash, str) else None)

    def download_task(
        self, task_code: str, *, qr_format: bool = False
    ) -> DownloadedTask:
        """Download the task stored under a code.

        Args:
            task_code: The task's code, or its hash.
            qr_format: Ask for the QR format's JSON (the service's "version
                2") instead of the full format.

        Returns:
            The task as sent; :meth:`DownloadedTask.parse` reads either format.

        Raises:
            TaskNotFoundError: If the service holds no task under that code.
            XContestError: If the service was not reached or refused.
        """
        endpoint = "loadV2" if qr_format else "load"
        response = self._request(
            "GET",
            f"/api/xctsk/{endpoint}/{quote(task_code, safe='')}",
            f"downloading task {task_code!r}",
            task_code=task_code,
        )
        headers = response.headers
        return DownloadedTask(
            payload=response.text,
            author=headers.get("Author"),
            last_modified=headers.get("Last-Modified"),
            task_code=headers.get("Task-Code"),
            task_hash=headers.get("Task-Hash"),
        )

    def qr_code_svg(self, task: Task | str) -> str:
        """Have the service draw a task's QR code.

        Nothing is stored. To draw one without the service, see
        :func:`~pyxctsk.generate_qrcode_image`.

        Args:
            task: The task, as for :meth:`upload_task`.

        Returns:
            The QR code as an SVG document.

        Raises:
            XContestError: If the service was not reached or refused the task.
        """
        response = self._request(
            "POST",
            "/api/xctsk/qr",
            "asking for the QR code",
            data=_payload(task),
            headers=_JSON,
        )
        return response.text

    def task_page_url(self, task_code: str) -> str:
        """The address of the page the service shows for a task.

        Args:
            task_code: The task's code, or its hash.

        Returns:
            The URL of the page: the task's summary, map and QR code.
        """
        return f"{self.base_url}{self._task_page_path(task_code)}"

    def download_task_page(self, task_code: str) -> str:
        """Download the page the service shows for a task.

        Args:
            task_code: The task's code, or its hash.

        Returns:
            The page's HTML.

        Raises:
            TaskNotFoundError: If the service holds no task under that code.
            XContestError: If the service was not reached or refused.
        """
        response = self._request(
            "GET",
            self._task_page_path(task_code),
            f"downloading the page of task {task_code!r}",
            task_code=task_code,
        )
        return response.text

    @staticmethod
    def _task_page_path(task_code: str) -> str:
        """The task page's path and query."""
        return f"/xctsk/load?taskCode={quote(task_code, safe='')}"

    def _request(
        self,
        method: str,
        path: str,
        action: str,
        *,
        task_code: str | None = None,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> "requests.Response":
        """Send one request and hand back its answer, if that is a 200.

        Args:
            method: ``GET`` or ``POST``.
            path: The path and query, from the base URL.
            action: What the request is for, to start the error message.
            task_code: The code a 404 means is unknown.
            data: The request body.
            headers: The request headers.

        Returns:
            The response, read as UTF-8 unless it names a charset.

        Raises:
            TaskNotFoundError: On a 404, when ``task_code`` is given.
            XContestError: On any other failure.
        """
        try:
            response = self._session.request(
                method,
                self.base_url + path,
                data=data,
                headers=headers,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise XContestError(f"{action} failed: {exc}") from exc
        # The format is UTF-8 by its spec. Without this, requests guesses the
        # charset of a body whose headers name none, and can guess wrong.
        if response.encoding is None:
            response.encoding = "utf-8"
        if response.status_code == 404 and task_code is not None:
            raise TaskNotFoundError(task_code, response.text)
        if response.status_code != 200:
            raise XContestError(
                f"{action} failed with status {response.status_code}: {response.text}",
                response.status_code,
                response.text,
            )
        return response
