# ADR 0005: The task service client is a library module behind an extra

Date: 2026-12-12 · Status: Accepted

## Context

XContest's task service at `tools.xcontest.org` stores an uploaded task under a
short task code. Its client lived in `scripts/xcontest_client.py`, outside the
published wheel, so xctsk-viewer, a public app that depends on pyxctsk, carried
its own copy of the download half: the same `requests` session, retry setup and
endpoint choice.

The core package has never opened a connection, and its dependencies are
`click`, `pyproj`, `scipy` and `simplekml`.

## Decision

- **The client is `pyxctsk.xcontest`**, a top-level module beside `parser.py`
  and `cli.py`. Like the CLI it sits above the front door, using `parse_task`
  and `Task.to_json()`; none of the four packages may import it.
- **`requests` is the `xcontest` extra**, guarded like the `qr` extra's
  dependencies. The module imports without it and
  `MissingXContestSupportError` names the extra when a client is constructed.
- **`pyxctsk/__init__.py` does not import the module.** A program that only
  reads and measures tasks loads no HTTP stack, extra installed or not. The
  cost is one more import line for a caller.
- **Methods return values and raise `XContestError`.** `download_task` returns a
  `DownloadedTask` (the payload as sent, the headers, `parse()` for a `Task`),
  `upload_task` an `UploadedTask`. `TaskNotFoundError` is the 404, and
  `status_code` tells the rest apart, `None` when the service never answered.
  The script's `(success, message)` tuples and the app's four-element tuple
  were two renderings of this.
- **The batch helpers stay in `scripts/`**, as `xcontest_batch.py` on top of
  the library client. Walking a directory, printing progress, pausing a second
  between requests, and refusing paths outside the working directory are a
  command-line tool's policy. A library that slept and printed would need
  options for both, and the app has no use for either.
- **No test calls the service.** `tests/xcontest_service.py` replays the
  responses saved in `tests/data/xcontest/` from a loopback HTTP server, so the
  real `requests` stack runs, retries included.

Three things differ from both earlier copies, each on purpose:

- A body whose headers name no charset is read as UTF-8, the format's encoding.
  `requests` guesses otherwise, and read `{"n":"aüb","d":"üüü"}` as CP949.
- When the retries run out on a 429 or a retried 5xx, the error carries that status. The
  copies reported urllib3's "too many 503 error responses" as a network error.
- A task code is percent-quoted into the URL, so text from a web form stays one
  path segment.

## Consequences

- xctsk-viewer can delete its session setup and `download_task_data` and catch
  two exception types instead.
- A string handed to `upload_task` reaches the service byte for byte. The
  script used to parse the file and let `requests` write it again.
- The plain-number answer of older servers to an upload is no longer read: the
  service documents `{"taskCode": ..., "taskHash": ...}`, and an answer without
  a task code is an `XContestError`.
- The `pyxctsk` CLI has no upload or download command. Nothing asked for one,
  and it would make the CLI's error tuple and `--help` depend on an extra.
- `tests/data/xcontest/` holds recordings, made by uploading the corpus task
  `task_bevo`. Two bodies, the QR code's SVG and the task page, are too
  large to keep and are replaced by stand-ins; their README says which.
