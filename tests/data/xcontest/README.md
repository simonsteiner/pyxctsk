# Saved task service responses

What XContest's task service at `tools.xcontest.org` answers, one response per
file, for the tests of `pyxctsk.xcontest`. No test calls the service:
[`tests/xcontest_service.py`](../../xcontest_service.py) replays these from a
server on the loopback interface.

Each file is a status line, the headers, a blank line and the body, as
`curl -i` prints a response. One newline at the end of the file belongs to the
file, not to the body.

| file | request | where it comes from |
| --- | --- | --- |
| `not_found.txt` | `GET /api/xctsk/load/<unknown code>` | Recorded from the service on 2026-12-12. `loadV2` answers the same. |
| `download_full_format.txt` | `GET /api/xctsk/load/bevo` | The body is `reference_tasks/xctsk/task_bevo.xctsk`, which the service sent when that task was downloaded. The headers are written from the service's API description. |
| `download_qr_format.txt` | `GET /api/xctsk/loadV2/bevo` | The body is `reference_tasks/qrcode_string/task_bevo.txt` without its `XCTSK:` prefix. The headers are written from the API description. |
| `upload.txt` | `POST /api/xctsk/save` | The example in the API description. |
| `qr_code.txt` | `POST /api/xctsk/qr` | Written by hand: a small SVG standing in for the QR code. |
| `task_page.txt` | `GET /xctsk/load?taskCode=bevo` | Written by hand: a stub of the task page. |

Only `not_found.txt` is a recording. The task code `bevo` has expired on the
service (it keeps a code for one month), so the successful answers could not be
recorded without uploading a task. Their shape follows the API description at
<https://tools.xcontest.org/xctsk/>, read on 2026-12-12:

- `POST /api/xctsk/save` answers `{"taskCode": "baba", "taskHash": "aabbccddeeff0011"}`.
- `GET /api/xctsk/load/<task code>` sends `Last-Modified`, `Author` and
  `Task-Hash` headers, and a `Task-Code` header while the code is still valid.
- `GET /api/xctsk/loadV2/<task code>` sends the task "in version 2 format (the
  same encoding used by the QR code)".

To replace a file with a recording, save `curl -i` output over it and set the
status line's protocol to `HTTP/1.1`.
