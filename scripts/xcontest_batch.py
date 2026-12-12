"""
The batch loops of `xcontest_xctsk_tool.py`, on pyxctsk's task service client.

`pyxctsk.xcontest.XContestClient` makes the requests. What is here is the
tool's own: reading and writing files inside the working directory, printing
progress and pausing between requests. The four `*_file` functions do one
task each and return a message for the tool to print; `upload_directory`,
`download_tasks`, `download_html_tasks` and `process_all_tasks` loop over many.
"""

import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pyxctsk.xcontest import XContestClient, XContestError


def safe_path(path: Path) -> Path:
    """Resolve a path the tool was given, refusing one outside the working directory.

    Args:
        path (Path): A file path from the command line, or built from one.

    Returns:
        Path: The canonical path.

    Raises:
        ValueError: If the path resolves outside the directory the tool runs in.
    """
    resolved = os.path.realpath(path)
    base_dir = os.path.realpath(os.getcwd())
    if resolved != base_dir and not resolved.startswith(base_dir + os.sep):
        raise ValueError(f"path {str(path)!r} is outside the allowed directory")
    return Path(resolved)


def _read_task_file(xctsk_file: Path) -> str:
    """Read a task file's text, refusing one that is not JSON.

    Raises:
        FileNotFoundError: If there is no such file.
        ValueError: If it is outside the working directory or is not JSON.
    """
    with open(safe_path(xctsk_file), "r", encoding="utf-8") as f:
        text = f.read()
    json.loads(text)
    return text


def _write_file(output_file: Path, text: str) -> None:
    """Write text to a file inside the working directory, making its folder."""
    output_path = safe_path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text)


def upload_file(
    client: XContestClient, xctsk_file: Path, author: Optional[str] = None
) -> Tuple[Optional[str], str]:
    """
    Uploads an XCTSK file, as it is on disk, and retrieves the task code.

    Args:
        client (XContestClient): The task service client.
        xctsk_file (Path): Path to the XCTSK file.
        author (Optional[str]): Author name.

    Returns:
        Tuple[Optional[str], str]: Tuple of (task_code, message). task_code is None if upload fails.
    """
    try:
        text = _read_task_file(xctsk_file)
    except (FileNotFoundError, ValueError) as e:  # JSONDecodeError is a ValueError
        return None, f"Error reading file {xctsk_file}: {e}"

    try:
        uploaded = client.upload_task(text, author)
    except XContestError as e:
        return None, f"Error: {e}"
    return (
        uploaded.task_code,
        f"Successfully uploaded {xctsk_file.name}, task code: {uploaded.task_code}",
    )


def download_task_file(
    client: XContestClient, task_code: str, output_file: Path, version: int = 1
) -> Tuple[bool, str]:
    """
    Downloads a task by code and saves it.

    Args:
        client (XContestClient): The task service client.
        task_code (str): The task code to download.
        output_file (Path): Path where to save the downloaded task.
        version (int): API version (1, the full format, or 2, the QR format).

    Returns:
        Tuple[bool, str]: Tuple of (success, message).
    """
    try:
        downloaded = client.download_task(task_code, qr_format=version == 2)
    except XContestError as e:
        return False, f"Error: {e}"
    _write_file(output_file, downloaded.payload)

    metadata_str = ""
    if downloaded.author or downloaded.last_modified:
        metadata_str = f" (Author: {downloaded.author or 'Unknown'}, Modified: {downloaded.last_modified or 'Unknown'})"
    return True, f"Downloaded task {task_code} to {output_file}{metadata_str}"


def qr_code_file(
    client: XContestClient, xctsk_file: Path, output_file: Path
) -> Tuple[bool, str]:
    """
    Has the service draw the QR code of an XCTSK file and saves the SVG.

    Args:
        client (XContestClient): The task service client.
        xctsk_file (Path): Path to the XCTSK file.
        output_file (Path): Path where to save the QR code SVG.

    Returns:
        Tuple[bool, str]: Tuple of (success, message).
    """
    try:
        text = _read_task_file(xctsk_file)
    except (FileNotFoundError, ValueError) as e:  # JSONDecodeError is a ValueError
        return False, f"Error reading file {xctsk_file}: {e}"

    try:
        svg = client.qr_code_svg(text)
    except XContestError as e:
        return False, f"Error: {e}"
    _write_file(output_file, svg)
    return True, f"Generated QR code for {xctsk_file.name} -> {output_file}"


def download_html_file(
    client: XContestClient, task_code: str, output_file: Path
) -> Tuple[bool, str]:
    """
    Downloads the HTML page of a task and saves it.

    Args:
        client (XContestClient): The task service client.
        task_code (str): The task code to download HTML for.
        output_file (Path): Path where to save the HTML content.

    Returns:
        Tuple[bool, str]: Tuple of (success, message).
    """
    try:
        html = client.download_task_page(task_code)
    except XContestError as e:
        return False, f"Error: {e}"
    _write_file(output_file, html)
    return True, f"Downloaded HTML for task {task_code} to {output_file}"


def upload_directory(
    client: XContestClient, directory: Path, author: Optional[str] = None
) -> Dict[str, str]:
    """
    Uploads all XCTSK files in a directory to the task service.

    Args:
        client (XContestClient): The task service client.
        directory (Path): Directory containing XCTSK files.
        author (Optional[str]): Author name for uploads.

    Returns:
        Dict[str, str]: Dictionary mapping filenames to task codes.
    """
    results = {}
    xctsk_files = list(directory.glob("*.xctsk"))

    if not xctsk_files:
        print(f"No XCTSK files found in {directory}")
        return results

    print(f"Found {len(xctsk_files)} XCTSK files to upload...")

    for i, xctsk_file in enumerate(xctsk_files, 1):
        print(f"[{i}/{len(xctsk_files)}] Uploading {xctsk_file.name}...")

        task_code, message = upload_file(client, xctsk_file, author)
        print(f"  {message}")

        if task_code:
            results[xctsk_file.name] = task_code

        # Add a small delay to be respectful to the server
        if i < len(xctsk_files):
            time.sleep(1)

    return results


def download_tasks(
    client: XContestClient, task_codes: List[str], output_dir: Path, version: int = 1
) -> List[str]:
    """
    Downloads multiple tasks by code from the task service.

    Args:
        client (XContestClient): The task service client.
        task_codes (List[str]): List of task codes to download.
        output_dir (Path): Output directory.
        version (int): API version (1 or 2).

    Returns:
        List[str]: List of success messages for each downloaded task.
    """
    results = []

    print(f"Downloading {len(task_codes)} tasks...")

    for i, task_code in enumerate(task_codes, 1):
        print(f"[{i}/{len(task_codes)}] Downloading task {task_code}...")

        output_file = output_dir / f"task_{task_code}.xctsk"
        success, message = download_task_file(client, task_code, output_file, version)
        print(f"  {message}")

        if success:
            results.append(message)

        # Add a small delay to be respectful to the server
        if i < len(task_codes):
            time.sleep(1)

    return results


def download_html_tasks(
    client: XContestClient, task_codes: List[str], output_dir: Path
) -> List[str]:
    """
    Downloads HTML pages for multiple tasks by code from the task service.

    Args:
        client (XContestClient): The task service client.
        task_codes (List[str]): List of task codes to download HTML for.
        output_dir (Path): Output directory.

    Returns:
        List[str]: List of success messages for each downloaded HTML page.
    """
    results = []

    print(f"Downloading HTML for {len(task_codes)} tasks...")

    for i, task_code in enumerate(task_codes, 1):
        print(f"[{i}/{len(task_codes)}] Downloading HTML for task {task_code}...")

        output_file = output_dir / f"task_{task_code}.html"
        success, message = download_html_file(client, task_code, output_file)
        print(f"  {message}")

        if success:
            results.append(message)

        # Add a small delay to be respectful to the server
        if i < len(task_codes):
            time.sleep(1)

    return results


def process_all_tasks(
    client: XContestClient,
    xctsk_directory: Path,
    html_output_dir: Path,
    author: Optional[str] = None,
    results_file: Optional[Path] = None,
) -> Tuple[Dict[str, str], List[str]]:
    """
    Uploads all XCTSK files in a directory and downloads their HTML pages.

    Args:
        client (XContestClient): The task service client.
        xctsk_directory (Path): Directory containing XCTSK files.
        html_output_dir (Path): Directory to save HTML files.
        author (Optional[str]): Author name for uploads.
        results_file (Optional[Path]): Optional file to save upload results.

    Returns:
        Tuple[Dict[str, str], List[str]]: Tuple of (upload_results, html_results).
    """
    print("=== Step 1: Uploading all XCTSK files ===")
    upload_results = upload_directory(client, xctsk_directory, author)

    if not upload_results:
        print("No files were uploaded successfully. Stopping.")
        return {}, []

    # Save upload results if requested
    if results_file:
        results_path = safe_path(results_file)
        results_path.parent.mkdir(parents=True, exist_ok=True)
        with open(results_path, "w") as f:
            json.dump(upload_results, f, indent=2)
        print(f"Upload results saved to {results_file}")

    print(f"\nUpload Summary: {len(upload_results)} files uploaded successfully")
    print("Task codes:")
    for filename, task_code in upload_results.items():
        print(f"  {filename}: {task_code}, {client.task_page_url(task_code)}")

    print("\n=== Step 2: Downloading HTML pages ===")
    task_codes = list(upload_results.values())
    html_results = download_html_tasks(client, task_codes, html_output_dir)

    print("\nProcess Summary:")
    print(f"  Uploaded: {len(upload_results)} XCTSK files")
    print(f"  Downloaded: {len(html_results)} HTML pages")

    return upload_results, html_results
