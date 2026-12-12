# Saved task service responses

What XContest's task service at `tools.xcontest.org` answers, one response per
file, for the tests of `pyxctsk.xcontest`. No test calls the service:
[`tests/xcontest_service.py`](../../xcontest_service.py) replays these from a
server on the loopback interface.

Each file is a status line, the headers, a blank line and the body, as
`curl -i` prints a response. The status line is rewritten from curl's `HTTP/2`
to `HTTP/1.1` and the header lines end in `\n`, not `\r\n`; the body is as
sent. One newline at the end of the file belongs to the file, not to the body.

All of them were recorded on 2026-12-12. To record the successful ones, the
reference task [`task_bevo.xctsk`](../reference_tasks/xctsk/task_bevo.xctsk)
was uploaded with `Author: pyxctsk tests`. The service gave it the task code
`sobo` (valid for a month) and the task hash `a17df735a5b61b74` (permanent).

| file | request |
| --- | --- |
| `upload.txt` | `POST /api/xctsk/save` with `task_bevo.xctsk` |
| `upload_refused.txt` | `POST /api/xctsk/save` with `{"taskType":"CLASSIC"}` |
| `download_full_format.txt` | `GET /api/xctsk/load/sobo` |
| `download_qr_format.txt` | `GET /api/xctsk/loadV2/sobo` |
| `not_found.txt` | `GET /api/xctsk/load/<unknown code>`; `loadV2` answers the same |
| `task_page_not_found.txt` | `GET /xctsk/load?taskCode=<unknown code>` |
| `qr_code.txt` | `POST /api/xctsk/qr` with `task_bevo.xctsk`; body replaced, see below |
| `task_page.txt` | `GET /xctsk/load?taskCode=sobo`; body replaced, see below |

Two bodies are too large to keep: the QR code is a 337 KB SVG and the task page
836 KB of HTML. Their status and headers are the recording; the body is a short
stand-in of the same type.

The service rewrites what it stores: `download_full_format.txt` holds
`task_bevo.xctsk` as compact JSON, not the indented file that was uploaded, and
`download_qr_format.txt` is not byte for byte the corpus's `XCTSK:` string. Both
parse to the same task as the corpus, which the tests assert.

To record a response again, save `curl -i` output over its file and make the
two rewrites above.
