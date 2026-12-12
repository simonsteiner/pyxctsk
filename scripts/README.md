# XCTSK Task Processing Scripts

Python automation scripts for extracting, converting, and managing paragliding/hang gliding competition tasks in the XCTrack format. These tools enable batch processing of competition task data, conversion between formats, and integration with the XContest tools API.

The scripts support workflows for extracting QR codes from HTML exports, parsing task metadata and turnpoints, and automating upload/download operations with the XContest web service. Designed for technical users working with large sets of competition tasks based on the XCTSK and XContest formats.

## Setup

These are repository utilities and are not included in the published
`pyxctsk` wheel. From the repository root, install their dependencies with:

```bash
uv sync --all-extras --group tools
```

Run commands through `uv run`, from `scripts/` (`cd scripts` first): the
examples below use paths relative to it, and `xcontest_xctsk_tool.py` reads and
writes only paths inside the directory it runs from.

The release tooling (`verify.sh`, `prepare_release.sh`, `release.sh`,
`changelog_extract.py`, `check_core_without_qr.py`,
`check_core_without_xcontest.py`) is covered in
[docs/releasing.md](../docs/releasing.md), and the map viewer in
[task_viewer/README.md](task_viewer/README.md). Repositories that inspired these
tools are listed in [external-repos.md](external-repos.md).

## Common Workflows

1. **Upload and Download**: Use `xcontest_xctsk_tool.py process` to upload XCTSK files and download HTML pages
2. **Extract Data**: Run `extract_task_data.py` to parse HTML exports into structured data
3. **Extract QR Codes**: Use `extract_qr_from_html.py` to decode QR codes from HTML files
4. **Validate**: Run test scripts to verify distance calculations and QR code generation

## Scripts

### `xcontest_xctsk_tool.py`

[`xcontest_xctsk_tool.py`](xcontest_xctsk_tool.py) is a CLI for batch uploading XCTSK files, downloading tasks and HTML pages, and downloading QR codes via the XContest REST API from <https://tools.xcontest.org/xctsk/>. Pauses between requests, prints the author and last-modified time when the server sends them, and supports both v1 and v2 API endpoints. The API client is the library's, [`pyxctsk.xcontest`](../src/pyxctsk/xcontest.py), which also does the retries; the file handling and the batch loops on top of it are in [`xcontest_batch.py`](xcontest_batch.py). It reads and writes only paths inside the directory it runs from; run it from `scripts/`, like the examples.

#### REST API Endpoints

The commands use these XContest tools REST API endpoints, and `html` fetches the task page `GET /xctsk/load?taskCode=<task code>`:

- **POST `/api/xctsk/qr`**
  - Upload a `.xctsk` file (Content-Type: `application/json`)
  - Returns: QR code as SVG image
  - Used by the `qr` command to generate QR codes server-side

- **POST `/api/xctsk/save`**
  - Upload a `.xctsk` file (Content-Type: `application/json`)
  - Returns: JSON `{"taskCode": ..., "taskHash": ...}`
  - Add header `Author:` to specify uploader (ASCII only)

- **GET `/api/xctsk/load/<task code>`**
  - Download task by code
  - Returns: `.xctsk` file
  - Response headers: `Last-modified`, `Author`

- **GET `/api/xctsk/loadV2/<task code>`**
  - Download task by code (version 2, QR code format)
  - Returns: QR code data

#### One-Command Processing

Process all XCTSK files and download HTML pages:

```bash
uv run python xcontest_xctsk_tool.py process --author "Your Name"
```

- Uploads all `.xctsk` files from `xctsk_files/` (`--xctsk-dir, -x`)
- Downloads HTML for each task to `downloaded_tasks/html/` (`--html-output, -o`)
- Saves upload results to `scripts/upload_results.json` (`--results-file, -r`)
- Defaults are relative to the script, not the working directory

#### Individual Commands

- **Upload**: `uv run python xcontest_xctsk_tool.py upload --directory xctsk_files --author "Your Name"`
  - `--directory, -d`: Directory containing XCTSK files (required)
  - `--author, -a`: Author name for uploads
  - `--results-file, -r`: File to save upload results in JSON format

- **Download tasks**: `uv run python xcontest_xctsk_tool.py download --codes abcd,efgh --output downloaded_tasks/xctsk`
  - `--codes, -c`: Comma-separated list of task codes (required)
  - `--output, -o`: Output directory (required)
  - `--version, -v`: API version (1 or 2, default: 1)

- **Download HTML**: `uv run python xcontest_xctsk_tool.py html --codes abcd,efgh --output downloaded_tasks/html`
  - `--codes, -c`: Comma-separated list of task codes (required)
  - `--output, -o`: Output directory (required)

- **Download QR code**: `uv run python xcontest_xctsk_tool.py qr --file task.xctsk --output qr.svg`
  - `--file, -f`: XCTSK file (required)
  - `--output, -o`: Output SVG file (required)
  - Uploads the XCTSK file to XContest API and downloads the generated QR code SVG

#### Notes

- Built-in 1s delay between requests (rate limiting)
- `--timeout` (default: 30s) and `--retries` (default: 3) are top-level options, so they go before the command: `xcontest_xctsk_tool.py --timeout 60 upload ...`
- For troubleshooting, ensure the `xcontest` extra is installed (`uv sync --all-extras --group tools`) and files are valid
- An upload sends the file's text as it is on disk

### `extract_task_data.py`

Copies the XCTrack HTML exports in `downloaded_tasks/html` to `downloaded_tasks/html_cleaned` with embedded images removed (skipping files already there), then parses `html_cleaned` with BeautifulSoup for task metadata, turnpoints and the embedded GeoJSON. The turnpoint table's number columns (`#`, radius, the km columns) are converted, keeping the text with a warning when a value doesn't parse; the two metadata distances fall back to `0.0` without a warning. Only the GeoJSON's structure is checked, not the coordinates. The parsing is in [`task_html_parser.py`](task_html_parser.py); `extract_task_data.py` reads the pages and writes the files.

#### Usage

```bash
# Clean downloaded_tasks/html, then process downloaded_tasks/html_cleaned
uv run python extract_task_data.py
```

#### Output Structure

- `downloaded_tasks/html_cleaned/`: HTML files with images removed
- `downloaded_tasks/json/`: Structured task data in JSON format
- `downloaded_tasks/geojson/`: Map data for visualization

### `extract_qr_from_html.py`

Locates base64-encoded SVG QR codes in HTML files, decodes and converts them to images, and extracts QR data using CairoSVG (SVG to PNG), OpenCV and zxing-cpp. Supports batch processing, intermediate PNG output (`-o`), and error handling for malformed images.

#### Usage Examples

```bash
# Process a single HTML file
uv run python extract_qr_from_html.py downloaded_tasks/html/task_bevo.html

# Process all HTML files in a directory
uv run python extract_qr_from_html.py downloaded_tasks/html/*.html

# Save intermediate PNG images
uv run python extract_qr_from_html.py downloaded_tasks/html/*.html -o output_images
```

#### Output Files

- QR code images: `downloaded_tasks/qrcode/[filename].png`
- Decoded text: `downloaded_tasks/qrcode/[filename].txt`

### `test_distance_calculations.py`

Validation script that compares optimized distance calculations with reference data from JSON files. It does not run at the moment: it imports `task_to_turnpoints` from a module that no longer exists (S8 in the [2026-11-23 architecture review](../docs/arch-review/2026-11-23-json-and-drawing/README.md)). The same check runs in the test suite as `tests/distance/test_xctrack_accuracy.py`.

### `test_qrcode_generation.py`

Test script for QR code generation functionality. Generates QR codes for the XCTSK files in `downloaded_tasks/xctsk` (`--xctsk-dir`) and compares them with the strings `extract_qr_from_html.py` wrote to `downloaded_tasks/qrcode` (`--expected-dir`), testing both string generation and PNG image output written to `downloaded_tasks/qrcode_test_output` (`--output-dir`). `--show-details` and `--show-mismatches` print more.

### `check_qr_deps.py`

Dependency checker for QR code functionality. Verifies that Pillow and zxing-cpp are installed and that a QR encode/decode roundtrip works. No system library is required.

## Project Structure

```text
scripts/
├── xcontest_xctsk_tool.py      # XContest API integration (command line)
├── xcontest_batch.py           # File handling and batch loops on pyxctsk.xcontest
├── extract_task_data.py        # HTML to JSON/GeoJSON conversion
├── task_html_parser.py         # Task page HTML to task data and GeoJSON
├── extract_qr_from_html.py     # QR code extraction from HTML
├── test_distance_calculations.py  # Distance calculation validation
├── test_qrcode_generation.py   # QR code generation testing
├── check_qr_deps.py           # Dependency verification
├── add_line_to_filenames.sh   # Adds `_line` to five line-goal tasks' downloaded files
├── goal_definition.txt        # Note on the spec's goal definition
├── path_opt/                  # Earlier route-optimizer experiments and the Ding-Xie-Jiang paper
├── task_viewer/               # Map viewer (see its README)
├── xctsk_files/               # Input for xcontest_xctsk_tool.py process
└── downloaded_tasks/          # Output directory structure
    ├── xctsk/                 # Downloaded .xctsk files
    ├── html/                  # Original HTML files
    ├── html_cleaned/          # Processed HTML files
    ├── json/                  # Extracted task data
    ├── geojson/              # Map visualization data
    ├── qrcode/               # QR code images and text
    └── qrcode_test_output/   # test_qrcode_generation.py output
```
