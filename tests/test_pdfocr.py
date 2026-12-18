"""Black-box CLI tests: invoke the pdfocr script as a subprocess and
check its exit codes and stdout/stderr, the same way a shell would."""

import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import requests

SCRIPT = Path(__file__).parent.parent / "pdfocr"

EX_OK = 0
EX_USAGE = 64
EX_NOINPUT = 66
EX_UNAVAILABLE = 69
EX_CANTCREAT = 73
EX_PROTOCOL = 76
EX_CONFIG = 78


def run(args, env=None, input=None, cwd=None):
    binary = isinstance(input, bytes)
    result = subprocess.run(
        [str(SCRIPT), *args],
        capture_output=True,
        text=not binary,
        env=env,
        input=input,
        cwd=cwd,
    )
    if binary:
        result.stdout = result.stdout.decode("utf-8", errors="replace")
        result.stderr = result.stderr.decode("utf-8", errors="replace")
    return result


def script_version():
    match = re.search(r'VERSION = "([\d.]+)"', SCRIPT.read_text())
    assert match, "could not find VERSION in script"
    return match.group(1)


def env_without_api_key(tmp_path):
    """A clean environment with no ~/.env and no API keys or backend override,
    so tests don't depend on (or clobber) the developer's real config."""
    env = os.environ.copy()
    env.pop("MISTRAL_API_KEY", None)
    env.pop("DATALAB_API_KEY", None)
    env.pop("PDFOCR_BACKEND", None)
    env["HOME"] = str(tmp_path)
    return env


def make_minimal_pdf(path):
    """Writes a minimal, syntactically valid single-page PDF (with correct
    xref offsets) containing the text 'Hello World', for real-API tests."""
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R "
        b"/Resources << /Font << /F1 4 0 R >> >> "
        b"/MediaBox [0 0 200 200] /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    stream = b"BT /F1 24 Tf 20 100 Td (Hello World) Tj ET"
    objects.append(
        b"5 0 obj\n<< /Length %d >>\nstream\n%s\nendstream\nendobj\n"
        % (len(stream), stream)
    )

    body = b"%PDF-1.4\n"
    offsets = []
    for obj in objects:
        offsets.append(len(body))
        body += obj

    xref_offset = len(body)
    xref = b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        xref += b"%010d 00000 n \n" % off

    trailer = (
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF"
        % (len(objects) + 1, xref_offset)
    )
    path.write_bytes(body + xref + trailer)


HAS_REAL_KEY = os.path.exists(os.path.expanduser("~/.env"))


@pytest.fixture
def no_real_dotenv():
    """python-dotenv's load_dotenv() searches upward from the script's own
    file location (not cwd, not $HOME) for a bare '.env' — so simulating
    "no key present" on a machine that has a real ~/.env requires actually
    moving it aside. Always restored, even if the test fails."""
    real_env = Path.home() / ".env"
    backup = Path.home() / ".env.pytest-bak"
    moved = real_env.exists()
    if moved:
        shutil.move(str(real_env), str(backup))
    try:
        yield
    finally:
        if moved:
            shutil.move(str(backup), str(real_env))


def test_version():
    result = run(["--version"])
    assert result.returncode == EX_OK
    assert script_version() in result.stdout


def test_version_short_flag():
    result = run(["-V"])
    assert result.returncode == EX_OK
    assert script_version() in result.stdout


def test_help():
    result = run(["--help"])
    assert result.returncode == EX_OK
    assert "usage:" in result.stdout


def test_missing_input_file(tmp_path):
    result = run(["nonexistent.pdf"], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_NOINPUT
    assert "not found" in result.stderr


def test_missing_api_key(tmp_path, no_real_dotenv):
    real_pdf = tmp_path / "in.pdf"
    real_pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    result = run([str(real_pdf)], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_CONFIG
    assert "MISTRAL_API_KEY" in result.stderr


def test_usage_error_multiple_files_with_explicit_output(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    a.write_bytes(b"%PDF-1.4\n%%EOF")
    b.write_bytes(b"%PDF-1.4\n%%EOF")
    result = run(
        [str(a), str(b), "-o", "out.md"], env=env_without_api_key(tmp_path)
    )
    assert result.returncode == EX_USAGE
    assert "single explicit -o path" in result.stderr


def test_usage_error_double_stdin(tmp_path):
    result = run(["-", "-"], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_USAGE
    assert "stdin" in result.stderr


def test_stdout_only_carries_output_on_error(tmp_path):
    """Diagnostics must go to stderr so stdout stays pipeable."""
    result = run(["nonexistent.pdf"], env=env_without_api_key(tmp_path))
    assert result.stdout == ""


def test_batch_continues_past_a_failing_file(tmp_path):
    """With multiple inputs, one missing file shouldn't stop the others
    from being attempted — and the overall exit code is generic (1),
    not the specific single-file code."""
    good = tmp_path / "good.pdf"
    good.write_bytes(b"%PDF-1.4\n%%EOF")
    result = run(
        ["missing-1.pdf", str(good), "-f"],
        env=env_without_api_key(tmp_path),
        cwd=tmp_path,
    )
    assert result.returncode == 1
    assert "missing-1.pdf" in result.stderr
    assert "not found" in result.stderr


def test_rejects_non_pdf(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("hi")
    result = run([str(note), "-f"], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_NOINPUT
    assert "not a PDF" in result.stderr


def test_expands_quoted_glob(tmp_path, no_real_dotenv):
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4\n%%EOF")
    (tmp_path / "b.pdf").write_bytes(b"%PDF-1.4\n%%EOF")
    (tmp_path / "c.txt").write_text("x")
    # Glob expands to two PDFs; then missing API key proves both were accepted.
    result = run(["*.pdf"], env=env_without_api_key(tmp_path), cwd=tmp_path)
    assert result.returncode == EX_CONFIG
    assert "MISTRAL_API_KEY" in result.stderr
    assert "matched no files" not in result.stderr
    assert "not a PDF" not in result.stderr


def test_empty_glob(tmp_path):
    result = run(["*.pdf", "-f"], env=env_without_api_key(tmp_path), cwd=tmp_path)
    assert result.returncode == EX_NOINPUT
    assert "matched no files" in result.stderr


def load_pdfocr_module():
    loader = SourceFileLoader("pdfocr_mod", str(SCRIPT))
    spec = spec_from_loader("pdfocr_mod", loader)
    mod = module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@contextmanager
def mock_mistral_api(responder):
    """Run a local HTTP server mimicking Mistral API endpoints.

    responder(method, path) -> (status_code, body, content_type)
    where body may be a dict/list (JSON-encoded), str, or bytes.
    """
    requests_log = []

    class Handler(BaseHTTPRequestHandler):
        def _handle(self, method):
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            requests_log.append((method, self.path))
            status, body, content_type = responder(method, self.path)
            if isinstance(body, (dict, list)):
                payload = json.dumps(body).encode("utf-8")
            elif isinstance(body, str):
                payload = body.encode("utf-8")
            else:
                payload = body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_DELETE(self):
            self._handle("DELETE")

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", requests_log
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def env_with_mock_api(tmp_path, api_base):
    env = env_without_api_key(tmp_path)
    env["MISTRAL_API_KEY"] = "test-key"
    env["MISTRAL_API_BASE"] = api_base
    return env


def test_api_error_402_includes_mistral_json_message(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        if method == "POST" and path == "/v1/files":
            return 200, {"id": "file-123"}, "application/json"
        if method == "GET" and path.startswith("/v1/files/file-123/url"):
            return 200, {"url": "https://example.invalid/signed.pdf"}, "application/json"
        if method == "POST" and path == "/v1/ocr":
            return (
                402,
                {
                    "object": "error",
                    "message": "Monthly spend limit exceeded",
                    "type": "invalid_request_error",
                    "param": None,
                    "code": "3505",
                },
                "application/json",
            )
        if method == "DELETE" and path == "/v1/files/file-123":
            return 200, {"deleted": True}, "application/json"
        return 404, {"detail": "not found"}, "application/json"

    with mock_mistral_api(responder) as (base_url, log):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert result.stdout == ""
    assert "402 Client Error" in result.stderr
    assert "Monthly spend limit exceeded (code: 3505)" in result.stderr
    assert ("DELETE", "/v1/files/file-123") in log


def test_api_error_upload_includes_detail_field(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        return 401, {"detail": "Invalid API key"}, "application/json"

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "Error uploading file:" in result.stderr
    assert "Invalid API key" in result.stderr


def test_api_error_validation_list_formatted(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        if method == "POST" and path == "/v1/files":
            return 200, {"id": "file-1"}, "application/json"
        if method == "GET" and path.startswith("/v1/files/file-1/url"):
            return 200, {"url": "https://example.invalid/signed.pdf"}, "application/json"
        if method == "POST" and path == "/v1/ocr":
            return (
                422,
                {
                    "detail": [
                        {"loc": ["body", "document"], "msg": "Field required", "type": "missing"}
                    ]
                },
                "application/json",
            )
        return 200, {"deleted": True}, "application/json"

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "body.document: Field required" in result.stderr


def test_api_error_nested_error_and_redundant_code(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        return (
            402,
            {"error": {"message": "Insufficient credits", "code": "insufficient_credits"}},
            "application/json",
        )

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "Insufficient credits" in result.stderr
    assert "(code:" not in result.stderr


def test_api_error_skips_code_matching_http_status(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        return (
            402,
            {"message": "Workspace billing inactive", "code": 402},
            "application/json",
        )

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "Workspace billing inactive" in result.stderr
    assert "(code: 402)" not in result.stderr


def test_api_error_plain_text_body_collapsed_to_single_line(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        return 400, "upstream gateway rejected request\n  please retry", "text/plain"

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "upstream gateway rejected request please retry" in result.stderr


def test_api_error_omits_html_body(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        return (
            400,
            "<!DOCTYPE html><html><body><h1>Bad Request</h1></body></html>",
            "text/html; charset=utf-8",
        )

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "400 Client Error" in result.stderr
    assert "<html>" not in result.stderr
    assert " — " not in result.stderr


def test_api_error_empty_and_duplicate_reason_omit_separator(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    for body, ctype in [("", "text/plain"), ({"message": "Payment Required"}, "application/json")]:
        with mock_mistral_api(lambda m, p, b=body, c=ctype: (402, b, c)) as (base_url, _):
            result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))
        assert result.returncode == EX_UNAVAILABLE
        assert "402 Client Error" in result.stderr
        assert " — " not in result.stderr


def test_api_error_truncates_long_message(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    long_msg = "detail " * 80

    with mock_mistral_api(lambda m, p: (400, {"message": long_msg}, "application/json")) as (
        base_url,
        _,
    ):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_UNAVAILABLE
    assert "..." in result.stderr
    error_line = result.stderr.strip().splitlines()[-1]
    assert len(error_line) < len(long_msg)


def test_api_error_delete_warning_includes_detail(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    def responder(method, path):
        if method == "POST" and path == "/v1/files":
            return 200, {"id": "file-99"}, "application/json"
        if method == "GET" and path.startswith("/v1/files/file-99/url"):
            return 200, {"url": "https://example.invalid/signed.pdf"}, "application/json"
        if method == "POST" and path == "/v1/ocr":
            return 200, {"pages": [{"markdown": "# Hello"}]}, "application/json"
        if method == "DELETE" and path == "/v1/files/file-99":
            return 403, {"message": "File already removed"}, "application/json"
        return 404, {}, "application/json"

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_OK
    assert result.stdout.strip() == "# Hello"
    assert "Could not delete remote file file-99" in result.stderr
    assert "File already removed" in result.stderr


def test_format_request_error_without_response():
    mod = load_pdfocr_module()
    err = requests.exceptions.ConnectionError("connection refused")
    assert mod.format_request_error(err) == "connection refused"


def test_session_retries_preserve_final_http_response():
    """raise_on_status=False lets exhausted 429/5xx retries reach raise_for_status()
    with the API's response body intact."""
    mod = load_pdfocr_module()
    session = mod.create_session()
    adapter = session.get_adapter("https://api.mistral.ai")
    assert adapter.max_retries.raise_on_status is False

    # Drive the real session with fast retries against a local 429 responder to
    # confirm the exhausted 429 response body reaches format_request_error().
    adapter.max_retries.total = 1
    adapter.max_retries.backoff_factor = 0
    http_adapter = session.get_adapter("http://")
    http_adapter.max_retries.total = 1
    http_adapter.max_retries.backoff_factor = 0

    with mock_mistral_api(
        lambda m, p: (429, {"message": "Service tier capacity exceeded"}, "application/json")
    ) as (base_url, log):
        with pytest.raises(requests.exceptions.HTTPError) as exc_info:
            resp = session.post(f"{base_url}/v1/ocr", json={})
            resp.raise_for_status()

    assert len(log) == 2
    formatted = mod.format_request_error(exc_info.value)
    assert "429 Client Error" in formatted
    assert "Service tier capacity exceeded" in formatted


def test_api_429_retries_then_succeeds(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ocr_calls = 0

    def responder(method, path):
        nonlocal ocr_calls
        if method == "POST" and path == "/v1/files":
            return 200, {"id": "file-429"}, "application/json"
        if method == "GET" and path.startswith("/v1/files/file-429/url"):
            return 200, {"url": "https://example.invalid/signed.pdf"}, "application/json"
        if method == "POST" and path == "/v1/ocr":
            ocr_calls += 1
            if ocr_calls == 1:
                return 429, {"message": "Rate limit exceeded"}, "application/json"
            return 200, {"pages": [{"markdown": "Recovered after 429"}]}, "application/json"
        return 200, {"deleted": True}, "application/json"

    with mock_mistral_api(responder) as (base_url, _):
        result = run([str(pdf)], env=env_with_mock_api(tmp_path, base_url))

    assert result.returncode == EX_OK
    assert ocr_calls == 2
    assert "Recovered after 429" in result.stdout


def make_stub_mistral_server(ocr_handler):
    """Run a local HTTP server mimicking Mistral's /v1/files and /v1/ocr API."""
    state = {"uploads": 0, "ocr_requests": [], "deleted_files": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code, obj):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            if self.path == "/v1/files":
                state["uploads"] += 1
                self._send_json(200, {"id": f"file-{state['uploads']}"})
            elif self.path == "/v1/ocr":
                payload = json.loads(raw_body.decode("utf-8"))
                call_idx = len(state["ocr_requests"])
                state["ocr_requests"].append(payload)
                resp = ocr_handler(payload, call_idx) if callable(ocr_handler) else ocr_handler
                self._send_json(200, resp)
            else:
                self._send_json(404, {"error": f"unexpected POST {self.path}"})

        def do_GET(self):
            if self.path.startswith("/v1/files/") and "/url" in self.path:
                file_id = self.path.split("/")[3]
                self._send_json(200, {"url": f"http://127.0.0.1/signed/{file_id}"})
            else:
                self._send_json(404, {"error": f"unexpected GET {self.path}"})

        def do_DELETE(self):
            if self.path.startswith("/v1/files/"):
                file_id = self.path.split("/")[3]
                state["deleted_files"].append(file_id)
                self._send_json(200, {"deleted": True})
            else:
                self._send_json(404, {"error": f"unexpected DELETE {self.path}"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    return server, base_url, state


def env_with_stub_api(tmp_path, base_url):
    return env_with_mock_api(tmp_path, base_url)


def test_images_requires_output_flag(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    result = run([str(pdf), "--images"], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_USAGE
    assert result.stdout == ""
    assert "-o" in result.stderr


def test_images_with_fast_rejected(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    result = run([str(pdf), "-f", "--images", "-o"], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_USAGE
    assert "--fast" in result.stderr


def test_images_materializes_sidecar_and_manifest(tmp_path):
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    jpeg_bytes = b"\xff\xd8\xff\xe0fake-jpeg-0"
    png_bytes = b"\x89PNG\r\n\x1a\nfake-png-1"

    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "# Chapter 1\n\n![img-0.jpeg](img-0.jpeg)\n\nProse.",
                "dimensions": {"width": 800, "height": 1000, "dpi": 150},
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "top_left_x": 80,
                        "top_left_y": 200,
                        "bottom_right_x": 720,
                        "bottom_right_y": 500,
                        "image_base64": "data:image/jpeg;base64,"
                        + base64.b64encode(jpeg_bytes).decode("ascii"),
                        "image_annotation": None,
                    }
                ],
            },
            {
                "index": 1,
                "markdown": "![Figure 2](img-1.png)\n\nMore prose.",
                "dimensions": {"width": 1000, "height": 1000, "dpi": 300},
                "images": [
                    {
                        "id": "img-1.png",
                        "top_left_x": 100,
                        "top_left_y": 100,
                        "bottom_right_x": 600,
                        "bottom_right_y": 400,
                        # Raw base64 without data URI prefix
                        "image_base64": base64.b64encode(png_bytes).decode("ascii"),
                        "image_annotation": None,
                    }
                ],
            },
        ],
    }

    server, base_url, state = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert state["ocr_requests"][0]["include_image_base64"] is True
    assert state["deleted_files"] == ["file-1"]

    md_path = tmp_path / "book-ocr.md"
    sidecar = tmp_path / "book-ocr.images"
    assert md_path.is_file()
    assert sidecar.is_dir()

    md_text = md_path.read_text(encoding="utf-8")
    assert "![img-0.jpeg](book-ocr.images/img-0.jpeg)" in md_text
    assert "![Figure 2](book-ocr.images/img-1.png)" in md_text

    assert (sidecar / "img-0.jpeg").read_bytes() == jpeg_bytes
    assert (sidecar / "img-1.png").read_bytes() == png_bytes

    manifest = json.loads((sidecar / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"] == "book.pdf"
    assert manifest["markdown"] == "book-ocr.md"
    assert manifest["model"] == "mistral-ocr-latest"
    assert len(manifest["images"]) == 2

    first = manifest["images"][0]
    assert first == {
        "id": "img-0.jpeg",
        "file": "img-0.jpeg",
        "page": 0,
        "sequence": 0,
        "bbox": {
            "top_left_x": 80,
            "top_left_y": 200,
            "bottom_right_x": 720,
            "bottom_right_y": 500,
        },
        "bbox_normalized": {"x0": 0.1, "y0": 0.2, "x1": 0.9, "y1": 0.5},
        "page_dimensions": {"width": 800, "height": 1000, "dpi": 150},
    }
    second = manifest["images"][1]
    assert second["id"] == "img-1.png"
    assert second["file"] == "img-1.png"
    assert second["page"] == 1
    assert second["sequence"] == 1
    assert second["bbox_normalized"] == {"x0": 0.1, "y0": 0.1, "x1": 0.6, "y1": 0.4}


def test_images_explicit_output_with_spaces_encodes_markdown_link(tmp_path):
    pdf = tmp_path / "in.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    out_md = tmp_path / "My Book.md"
    img_bytes = b"img-bytes"
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "dimensions": {"width": 100, "height": 100, "dpi": 72},
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "top_left_x": 0,
                        "top_left_y": 0,
                        "bottom_right_x": 50,
                        "bottom_right_y": 50,
                        "image_base64": "data:image/jpeg;base64,"
                        + base64.b64encode(img_bytes).decode("ascii"),
                    }
                ],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", str(out_md), "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert out_md.read_text(encoding="utf-8") == "![img-0.jpeg](My%20Book.images/img-0.jpeg)"
    assert (tmp_path / "My Book.images" / "img-0.jpeg").read_bytes() == img_bytes


def test_images_stdin_with_auto_output(tmp_path):
    img_bytes = b"stdin-image"
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "image_base64": "data:image/jpeg;base64,"
                        + base64.b64encode(img_bytes).decode("ascii"),
                    }
                ],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            ["-", "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
            input=b"%PDF-1.4\n%%EOF",
            cwd=tmp_path,
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert (tmp_path / "stdin-ocr.md").read_text(encoding="utf-8") == (
        "![img-0.jpeg](stdin-ocr.images/img-0.jpeg)"
    )
    assert (tmp_path / "stdin-ocr.images" / "img-0.jpeg").read_bytes() == img_bytes
    manifest = json.loads((tmp_path / "stdin-ocr.images" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"] == "-"
    assert manifest["markdown"] == "stdin-ocr.md"


def test_images_overwrites_existing_sidecar_cleanly(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    sidecar = tmp_path / "doc-ocr.images"
    sidecar.mkdir()
    (sidecar / "stale-old.jpeg").write_bytes(b"stale")

    img_bytes = b"fresh"
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "image_base64": base64.b64encode(img_bytes).decode("ascii"),
                    }
                ],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert not (sidecar / "stale-old.jpeg").exists()
    assert (sidecar / "img-0.jpeg").read_bytes() == img_bytes
    assert (sidecar / "manifest.json").is_file()


def test_images_zero_images_skips_empty_sidecar(tmp_path):
    pdf = tmp_path / "prose.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [{"index": 0, "markdown": "Just text.", "images": []}],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert (tmp_path / "prose-ocr.md").read_text(encoding="utf-8") == "Just text."
    assert not (tmp_path / "prose-ocr.images").exists()


def test_images_duplicate_ids_and_path_traversal_sanitized(tmp_path):
    pdf = tmp_path / "tricky.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    img_a = b"page0-img"
    img_b = b"page1-img"
    img_c = b"traversal-img"
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![a](img-0.jpeg)",
                "images": [
                    {"id": "img-0.jpeg", "image_base64": base64.b64encode(img_a).decode("ascii")}
                ],
            },
            {
                "index": 1,
                "markdown": "![b](img-0.jpeg)\n![c](../escape.jpeg)",
                "images": [
                    {"id": "img-0.jpeg", "image_base64": base64.b64encode(img_b).decode("ascii")},
                    {"id": "../escape.jpeg", "image_base64": base64.b64encode(img_c).decode("ascii")},
                ],
            },
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert not (tmp_path / "escape.jpeg").exists()
    sidecar = tmp_path / "tricky-ocr.images"
    assert (sidecar / "img-0.jpeg").read_bytes() == img_a
    assert (sidecar / "page1_img-0.jpeg").read_bytes() == img_b
    assert (sidecar / "escape.jpeg").read_bytes() == img_c

    md_text = (tmp_path / "tricky-ocr.md").read_text(encoding="utf-8")
    assert "![a](tricky-ocr.images/img-0.jpeg)" in md_text
    assert "![b](tricky-ocr.images/page1_img-0.jpeg)" in md_text
    assert "![c](tricky-ocr.images/escape.jpeg)" in md_text


def test_images_invalid_base64_returns_protocol_error_and_preserves_existing(tmp_path):
    pdf = tmp_path / "bad.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    sidecar = tmp_path / "bad-ocr.images"
    sidecar.mkdir()
    (sidecar / "keep.jpeg").write_bytes(b"existing")

    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [{"id": "img-0.jpeg", "image_base64": "data:image/jpeg;base64,!!!not-b64!!!"}],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_PROTOCOL
    assert (sidecar / "keep.jpeg").read_bytes() == b"existing"


def test_images_sidecar_path_is_file_returns_cantcreat(tmp_path):
    pdf = tmp_path / "blocked.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    (tmp_path / "blocked-ocr.images").write_text("not a dir")

    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [{"id": "img-0.jpeg", "image_base64": base64.b64encode(b"x").decode("ascii")}],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_CANTCREAT
    assert not (tmp_path / "blocked-ocr.md").exists()


def test_images_batch_multiple_files(tmp_path):
    a = tmp_path / "a.pdf"
    b = tmp_path / "b.pdf"
    a.write_bytes(b"%PDF-1.4\n%%EOF")
    b.write_bytes(b"%PDF-1.4\n%%EOF")

    def handler(payload, call_idx):
        data = f"img-from-{call_idx}".encode("ascii")
        return {
            "model": "mistral-ocr-latest",
            "pages": [
                {
                    "index": 0,
                    "markdown": "![img-0.jpeg](img-0.jpeg)",
                    "images": [{"id": "img-0.jpeg", "image_base64": base64.b64encode(data).decode("ascii")}],
                }
            ],
        }

    server, base_url, _ = make_stub_mistral_server(handler)
    try:
        result = run(
            [str(a), str(b), "-o", "--images"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert (tmp_path / "a-ocr.md").read_text(encoding="utf-8") == "![img-0.jpeg](a-ocr.images/img-0.jpeg)"
    assert (tmp_path / "b-ocr.md").read_text(encoding="utf-8") == "![img-0.jpeg](b-ocr.images/img-0.jpeg)"
    assert (tmp_path / "a-ocr.images" / "img-0.jpeg").read_bytes() == b"img-from-0"
    assert (tmp_path / "b-ocr.images" / "img-0.jpeg").read_bytes() == b"img-from-1"


def test_without_images_flag_creates_no_sidecar(tmp_path):
    pdf = tmp_path / "plain.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [{"id": "img-0.jpeg", "image_base64": None}],
            }
        ],
    }

    server, base_url, state = make_stub_mistral_server(ocr_response)
    try:
        result = run(
            [str(pdf), "-o"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert state["ocr_requests"][0]["include_image_base64"] is False
    assert (tmp_path / "plain-ocr.md").read_text(encoding="utf-8") == "![img-0.jpeg](img-0.jpeg)"
    assert not (tmp_path / "plain-ocr.images").exists()


def make_fake_imgcrush(bin_dir, script_body):
    bin_dir.mkdir(exist_ok=True)
    exe = bin_dir / "imgcrush"
    exe.write_text(f"#!{sys.executable}\n{script_body}", encoding="utf-8")
    exe.chmod(0o755)
    return exe


def test_crush_requires_images(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    result = run([str(pdf), "-o", "--crush"], env=env_without_api_key(tmp_path))
    assert result.returncode == EX_USAGE
    assert "--images" in result.stderr


def test_crush_missing_binary_fails_before_api_call(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    minimal_bin = tmp_path / "minimal-bin"
    minimal_bin.mkdir()
    (minimal_bin / "python3").symlink_to(sys.executable)

    server, base_url, state = make_stub_mistral_server({"pages": []})
    try:
        env = env_with_stub_api(tmp_path, base_url)
        env["PATH"] = str(minimal_bin)
        result = run([str(pdf), "-o", "--images", "--crush"], env=env)
    finally:
        server.shutdown()

    assert result.returncode == EX_UNAVAILABLE
    assert "imgcrush not found" in result.stderr
    assert state["uploads"] == 0


def test_crush_invokes_imgcrush_on_extracted_images_only(tmp_path):
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    log_path = tmp_path / "imgcrush-argv.json"
    bin_dir = tmp_path / "bin"
    make_fake_imgcrush(
        bin_dir,
        f"""
import json, sys
from pathlib import Path
args = sys.argv[1:]
Path({str(log_path)!r}).write_text(json.dumps(args), encoding="utf-8")
idx = args.index("--")
for p in args[idx + 1:]:
    path = Path(p)
    path.write_bytes(b"crushed:" + path.read_bytes())
""",
    )

    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)\n![img-1.png](img-1.png)",
                "dimensions": {"width": 100, "height": 100, "dpi": 72},
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "top_left_x": 0,
                        "top_left_y": 0,
                        "bottom_right_x": 50,
                        "bottom_right_y": 50,
                        "image_base64": "data:image/jpeg;base64,"
                        + base64.b64encode(b"raw-jpeg").decode("ascii"),
                    },
                    {
                        "id": "img-1.png",
                        "top_left_x": 50,
                        "top_left_y": 50,
                        "bottom_right_x": 100,
                        "bottom_right_y": 100,
                        "image_base64": "data:image/png;base64,"
                        + base64.b64encode(b"raw-png").decode("ascii"),
                    },
                ],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        env = env_with_stub_api(tmp_path, base_url)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        result = run([str(pdf), "-o", "--images", "--crush"], env=env)
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    argv = json.loads(log_path.read_text(encoding="utf-8"))
    assert argv[:4] == ["--no-backup", "--no-cache", "--quiet", "--"]
    passed_names = [Path(p).name for p in argv[4:]]
    assert passed_names == ["img-0.jpeg", "img-1.png"]
    assert "manifest.json" not in passed_names

    sidecar = tmp_path / "book-ocr.images"
    assert (sidecar / "img-0.jpeg").read_bytes() == b"crushed:raw-jpeg"
    assert (sidecar / "img-1.png").read_bytes() == b"crushed:raw-png"
    manifest = json.loads((sidecar / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["images"]) == 2
    assert (tmp_path / "book-ocr.md").is_file()


def test_crush_failure_exits_unavailable_and_preserves_existing_sidecar(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    sidecar = tmp_path / "doc-ocr.images"
    sidecar.mkdir()
    (sidecar / "keep.jpeg").write_bytes(b"original")

    bin_dir = tmp_path / "bin"
    make_fake_imgcrush(
        bin_dir,
        """
import sys
sys.stderr.write("corrupt image stream\\n")
sys.exit(1)
""",
    )

    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [{"id": "img-0.jpeg", "image_base64": base64.b64encode(b"x").decode("ascii")}],
            }
        ],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        env = env_with_stub_api(tmp_path, base_url)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        result = run([str(pdf), "-o", "--images", "--crush"], env=env)
    finally:
        server.shutdown()

    assert result.returncode == EX_UNAVAILABLE
    assert "imgcrush failed: corrupt image stream" in result.stderr
    assert (sidecar / "keep.jpeg").read_bytes() == b"original"
    assert not (tmp_path / "doc-ocr.md").exists()


def test_crush_zero_images_skips_imgcrush(tmp_path):
    pdf = tmp_path / "prose.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    marker = tmp_path / "called"
    bin_dir = tmp_path / "bin"
    make_fake_imgcrush(
        bin_dir,
        f"""
from pathlib import Path
Path({str(marker)!r}).write_text("should not run")
""",
    )

    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [{"index": 0, "markdown": "Text only.", "images": []}],
    }

    server, base_url, _ = make_stub_mistral_server(ocr_response)
    try:
        env = env_with_stub_api(tmp_path, base_url)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        result = run([str(pdf), "-o", "--images", "--crush"], env=env)
    finally:
        server.shutdown()

    assert result.returncode == EX_OK, result.stderr
    assert not marker.exists()
    assert not (tmp_path / "prose-ocr.images").exists()


# --- Backends, --model, and --describe tests ---


def test_backend_flag_conflicts_and_validation(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    env = env_without_api_key(tmp_path)

    res = run([str(pdf), "-f", "-b", "mistral"], env=env)
    assert res.returncode == EX_USAGE
    assert "--backend" in res.stderr

    res = run([str(pdf), "-f", "--model", "mistral-ocr-4-0"], env=env)
    assert res.returncode == EX_USAGE
    assert "--model" in res.stderr

    res = run([str(pdf), "-f", "--describe"], env=env)
    assert res.returncode == EX_USAGE
    assert "--describe" in res.stderr

    res = run([str(pdf), "-b", "digital", "--model", "foo"], env=env)
    assert res.returncode == EX_USAGE
    assert "digital" in res.stderr

    res = run([str(pdf), "-b", "digital", "--describe"], env=env)
    assert res.returncode == EX_USAGE
    assert "--describe" in res.stderr

    res = run([str(pdf), "-b", "chandra", "--model", "nonexistent"], env=env)
    assert res.returncode == EX_USAGE
    assert "Invalid --model" in res.stderr

    res = run([str(pdf), "-b", "chandra", "--model", "lite", "-o", "--images"], env=env)
    assert res.returncode == EX_USAGE
    assert "lite" in res.stderr

    res = run([str(pdf), "-b", "chandra", "--model", "lite", "--describe"], env=env)
    assert res.returncode == EX_USAGE
    assert "lite" in res.stderr


def test_invalid_env_backend_exits_config(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    env = env_without_api_key(tmp_path)
    env["PDFOCR_BACKEND"] = "bogus"
    res = run([str(pdf)], env=env)
    assert res.returncode == EX_CONFIG
    assert "PDFOCR_BACKEND" in res.stderr


def test_fast_ignores_pdfocr_backend_env(tmp_path):
    pdf = tmp_path / "doc.pdf"
    make_minimal_pdf(pdf)
    env = env_without_api_key(tmp_path)
    env["PDFOCR_BACKEND"] = "chandra"
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext not installed")
    res = run([str(pdf), "-f"], env=env)
    assert res.returncode == EX_OK, res.stderr
    assert "Hello World" in res.stdout


def test_chandra_missing_api_key_exits_config(tmp_path, no_real_dotenv):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    res = run([str(pdf), "-b", "chandra"], env=env_without_api_key(tmp_path))
    assert res.returncode == EX_CONFIG
    assert "DATALAB_API_KEY" in res.stderr


def test_mistral_model_override_sent_in_payload(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ocr_response = {"model": "mistral-ocr-4-0", "pages": [{"index": 0, "markdown": "Hi"}]}

    server, base_url, state = make_stub_mistral_server(ocr_response)
    try:
        res = run(
            [str(pdf), "--model", "mistral-ocr-4-0"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    assert state["ocr_requests"][0]["model"] == "mistral-ocr-4-0"
    assert "bbox_annotation_format" not in state["ocr_requests"][0]
    assert res.stdout.strip() == "Hi"


def test_mistral_describe_without_images_inlines_verbal_description(tmp_path):
    pdf = tmp_path / "chart.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ann_json = json.dumps({
        "image_type": "chart",
        "short_description": "Quarterly revenue bar chart",
        "summary": "Revenue rose from $1.0M in Q1 to $2.4M in Q4.",
    })
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "# Summary\n\n![img-0.jpeg](img-0.jpeg)\n\nEnd.",
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "image_base64": None,
                        "image_annotation": ann_json,
                    }
                ],
            }
        ],
    }

    server, base_url, state = make_stub_mistral_server(ocr_response)
    try:
        res = run([str(pdf), "--describe"], env=env_with_stub_api(tmp_path, base_url))
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    req = state["ocr_requests"][0]
    assert req["include_image_base64"] is False
    assert req["bbox_annotation_format"]["type"] == "json_schema"
    assert req["bbox_annotation_format"]["json_schema"]["strict"] is True
    assert "![Quarterly revenue bar chart](img-0.jpeg)" in res.stdout
    assert (
        "> **[Image (chart)]:** Revenue rose from $1.0M in Q1 to $2.4M in Q4."
        in res.stdout
    )
    assert not (tmp_path / "chart-ocr.images").exists()


def test_mistral_describe_with_images_writes_manifest_and_inline_md(tmp_path):
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ann_obj = {
        "image_type": "diagram",
        "short_description": "Client-server request flow",
        "summary": "Client sends HTTPS POST to API gateway, which forwards to OCR worker.",
    }
    ocr_response = {
        "model": "mistral-ocr-latest",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)\n\n![Existing caption](img-1.png)",
                "dimensions": {"width": 1000, "height": 1000, "dpi": 150},
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "top_left_x": 100,
                        "top_left_y": 100,
                        "bottom_right_x": 900,
                        "bottom_right_y": 500,
                        "image_base64": base64.b64encode(b"jpeg-0").decode("ascii"),
                        "image_annotation": json.dumps(ann_obj),
                    },
                    {
                        "id": "img-1.png",
                        "image_base64": base64.b64encode(b"png-1").decode("ascii"),
                        "image_annotation": "Plain string description from fallback.",
                    },
                ],
            }
        ],
    }

    server, base_url, state = make_stub_mistral_server(ocr_response)
    try:
        res = run(
            [str(pdf), "-o", "--images", "--describe"],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    assert state["ocr_requests"][0]["include_image_base64"] is True
    assert "bbox_annotation_format" in state["ocr_requests"][0]

    md = (tmp_path / "report-ocr.md").read_text(encoding="utf-8")
    assert "![Client-server request flow](report-ocr.images/img-0.jpeg)" in md
    assert (
        "> **[Image (diagram)]:** Client sends HTTPS POST to API gateway, "
        "which forwards to OCR worker."
        in md
    )
    assert "![Existing caption](report-ocr.images/img-1.png)" in md
    assert "> **[Image]:** Plain string description from fallback." in md

    manifest = json.loads(
        (tmp_path / "report-ocr.images" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["backend"] == "mistral"
    assert manifest["images"][0]["annotation"] == ann_obj
    assert manifest["images"][1]["annotation"] == "Plain string description from fallback."


def _parse_multipart_fields(content_type, raw_body):
    match = re.search(r'boundary=([^;\s]+)', content_type or "")
    assert match, f"missing multipart boundary in {content_type!r}"
    boundary = match.group(1).strip('"').encode("ascii")
    fields = {}
    for part in raw_body.split(b"--" + boundary):
        if not part or part in (b"--\r\n", b"--", b"\r\n"):
            continue
        if b"\r\n\r\n" not in part:
            continue
        header_blob, value = part.split(b"\r\n\r\n", 1)
        if value.endswith(b"\r\n"):
            value = value[:-2]
        header_text = header_blob.decode("utf-8", errors="replace")
        name_m = re.search(r'name="([^"]+)"', header_text)
        if not name_m:
            continue
        name = name_m.group(1)
        if 'filename="' in header_text:
            fields[name] = value
        else:
            fields[name] = value.decode("utf-8", errors="replace")
    return fields


def make_stub_datalab_server(poll_responses, submit_response=None, signed_result=None, submit_status=200):
    state = {
        "submits": [],
        "polls": [],
        "result_downloads": [],
    }
    poll_idx = {"n": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send_json(self, code, obj):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length)
            fields = _parse_multipart_fields(self.headers.get("Content-Type"), raw_body)
            state["submits"].append({
                "path": self.path,
                "api_key": self.headers.get("X-API-Key"),
                "fields": fields,
            })
            if self.path == "/api/v1/convert":
                if submit_response is not None:
                    self._send_json(submit_status, submit_response)
                else:
                    self._send_json(
                        submit_status,
                        {
                            "success": True,
                            "request_id": "req-1",
                            "request_check_url": f"http://127.0.0.1:{self.server.server_port}/api/v1/convert/req-1",
                        },
                    )
            else:
                self._send_json(404, {"detail": f"unexpected POST {self.path}"})

        def do_GET(self):
            if self.path.startswith("/api/v1/convert/"):
                state["polls"].append({
                    "path": self.path,
                    "api_key": self.headers.get("X-API-Key"),
                })
                idx = min(poll_idx["n"], len(poll_responses) - 1)
                poll_idx["n"] += 1
                resp = poll_responses[idx]
                if callable(resp):
                    resp = resp(self.server.server_port)
                self._send_json(200, resp)
            elif self.path == "/signed/result.json":
                state["result_downloads"].append({
                    "path": self.path,
                    "api_key": self.headers.get("X-API-Key"),
                })
                self._send_json(200, signed_result or {})
            else:
                self._send_json(404, {"detail": f"unexpected GET {self.path}"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}", state


def env_with_datalab(tmp_path, base_url):
    env = env_without_api_key(tmp_path)
    env["DATALAB_API_KEY"] = "dl-test-key"
    env["DATALAB_API_BASE"] = base_url
    env["DATALAB_POLL_INTERVAL"] = "0.01"
    env["DATALAB_POLL_TIMEOUT"] = "5"
    return env


def test_chandra_backend_polls_and_outputs_markdown(tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    server, base_url, state = make_stub_datalab_server(
        poll_responses=[
            {"status": "processing", "progress_percent": 40},
            {"status": "complete", "success": True, "markdown": "# Scanned Doc\n\nBody."},
        ]
    )
    try:
        res = run([str(pdf), "-b", "chandra"], env=env_with_datalab(tmp_path, base_url))
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    assert res.stdout.strip() == "# Scanned Doc\n\nBody."
    assert len(state["submits"]) == 1
    submit = state["submits"][0]
    assert submit["api_key"] == "dl-test-key"
    assert submit["fields"]["mode"] == "accurate"
    assert submit["fields"]["output_format"] == "markdown"
    assert submit["fields"]["disable_image_extraction"] == "true"
    assert submit["fields"]["disable_image_captions"] == "true"
    assert len(state["polls"]) == 2


def test_chandra_images_describe_model_and_crush(tmp_path):
    pdf = tmp_path / "hard.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    bin_dir = tmp_path / "bin"
    make_fake_imgcrush(
        bin_dir,
        """
import sys
from pathlib import Path
args = sys.argv[1:]
for p in args[args.index("--") + 1:]:
    path = Path(p)
    path.write_bytes(b"crushed:" + path.read_bytes())
""",
    )

    server, base_url, state = make_stub_datalab_server(
        poll_responses=[
            {
                "status": "complete",
                "success": True,
                "markdown": "# Figures\n\n![](_page_1_Figure_0.jpeg)\n",
                "images": {
                    "_page_1_Figure_0.jpeg": base64.b64encode(b"raw-fig").decode("ascii"),
                },
            }
        ]
    )
    try:
        env = env_with_datalab(tmp_path, base_url)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        res = run(
            [str(pdf), "-b", "chandra", "--model", "balanced", "-o", "--images", "--describe", "--crush"],
            env=env,
        )
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    submit = state["submits"][0]
    assert submit["fields"]["mode"] == "balanced"
    assert submit["fields"]["disable_image_extraction"] == "false"
    assert submit["fields"]["disable_image_captions"] == "false"

    md = (tmp_path / "hard-ocr.md").read_text(encoding="utf-8")
    assert "![](hard-ocr.images/_page_1_Figure_0.jpeg)" in md
    assert (tmp_path / "hard-ocr.images" / "_page_1_Figure_0.jpeg").read_bytes() == b"crushed:raw-fig"
    manifest = json.loads(
        (tmp_path / "hard-ocr.images" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["backend"] == "chandra"
    assert manifest["model"] == "balanced"
    assert manifest["images"][0]["page"] == 1


def test_chandra_downloads_signed_result_url_without_api_key(tmp_path):
    pdf = tmp_path / "big.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    server, base_url, state = make_stub_datalab_server(
        poll_responses=[
            lambda port: {
                "status": "complete",
                "success": True,
                "markdown": None,
                "result_url": f"http://127.0.0.1:{port}/signed/result.json",
            }
        ],
        signed_result={"markdown": "# From signed URL"},
    )
    try:
        env = env_with_datalab(tmp_path, base_url)
        env["PDFOCR_BACKEND"] = "chandra"
        res = run([str(pdf)], env=env)
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    assert res.stdout.strip() == "# From signed URL"
    assert len(state["result_downloads"]) == 1
    assert state["result_downloads"][0]["api_key"] is None


def test_chandra_failure_and_timeout(tmp_path):
    pdf = tmp_path / "bad.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    server, base_url, _ = make_stub_datalab_server(
        poll_responses=[{"status": "failed", "success": False, "error": "Corrupt PDF stream"}]
    )
    try:
        res = run([str(pdf), "-b", "chandra"], env=env_with_datalab(tmp_path, base_url))
    finally:
        server.shutdown()
    assert res.returncode == EX_UNAVAILABLE
    assert "Corrupt PDF stream" in res.stderr

    server2, base_url2, _ = make_stub_datalab_server(
        poll_responses=[{"status": "processing", "progress_percent": 10}]
    )
    try:
        env = env_with_datalab(tmp_path, base_url2)
        env["DATALAB_POLL_TIMEOUT"] = "0.05"
        res2 = run([str(pdf), "-b", "chandra"], env=env)
    finally:
        server2.shutdown()
    assert res2.returncode == EX_UNAVAILABLE
    assert "timed out" in res2.stderr

    server3, base_url3, _ = make_stub_datalab_server(
        poll_responses=[],
        submit_response={"detail": "Invalid API key"},
        submit_status=401,
    )
    try:
        res3 = run([str(pdf), "-b", "chandra"], env=env_with_datalab(tmp_path, base_url3))
    finally:
        server3.shutdown()
    assert res3.returncode == EX_UNAVAILABLE
    assert "Invalid API key" in res3.stderr


def make_born_digital_pdf(path, include_raster=True, include_vector=False):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Quarterly Report", fontsize=20)
    page.insert_text((72, 110), "Born-digital prose paragraph.", fontsize=12)

    if include_raster:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 80), False)
        pix.set_rect(pix.irect, (200, 40, 40))
        page.insert_image(pymupdf.Rect(72, 140, 272, 340), stream=pix.tobytes("png"))

    if include_vector:
        shape = page.new_shape()
        shape.draw_rect(pymupdf.Rect(72, 400, 200, 460))
        shape.draw_rect(pymupdf.Rect(300, 400, 428, 460))
        shape.draw_line((200, 430), (300, 430))
        shape.finish(color=(0, 0, 0), fill=(0.9, 0.95, 1.0), width=1.5)
        shape.commit()
        page.insert_text((100, 435), "Client", fontsize=12)
        page.insert_text((330, 435), "Server", fontsize=12)

    page.insert_text((72, 520), "Closing remarks.", fontsize=12)
    doc.save(str(path))
    doc.close()


def test_digital_backend_prose_only_derives_plain_md_and_skips_empty_sidecar(tmp_path):
    pytest.importorskip("pymupdf")
    pdf = tmp_path / "memo.pdf"
    make_born_digital_pdf(pdf, include_raster=False, include_vector=False)

    res = run([str(pdf), "-b", "digital", "-o", "--images"], env=env_without_api_key(tmp_path))
    assert res.returncode == EX_OK, res.stderr
    out_md = tmp_path / "memo.md"
    assert out_md.is_file()
    assert not (tmp_path / "memo-ocr.md").exists()
    assert not (tmp_path / "memo.images").exists()
    text = out_md.read_text(encoding="utf-8")
    assert "Quarterly Report" in text
    assert "Born-digital prose paragraph." in text


def test_digital_backend_extracts_raster_and_vector_images_with_manifest_and_crush(tmp_path):
    pytest.importorskip("pymupdf")
    pdf = tmp_path / "slides.pdf"
    make_born_digital_pdf(pdf, include_raster=True, include_vector=True)

    bin_dir = tmp_path / "bin"
    crushed_log = tmp_path / "crushed.json"
    make_fake_imgcrush(
        bin_dir,
        f"""
import json, sys
from pathlib import Path
args = sys.argv[1:]
paths = args[args.index("--") + 1:]
Path({str(crushed_log)!r}).write_text(json.dumps([Path(p).name for p in paths]), encoding="utf-8")
""",
    )

    env = env_without_api_key(tmp_path)
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    res = run([str(pdf), "-b", "digital", "-o", "--images", "--crush"], env=env)
    assert res.returncode == EX_OK, res.stderr

    out_md = tmp_path / "slides.md"
    sidecar = tmp_path / "slides.images"
    assert out_md.is_file()
    assert sidecar.is_dir()

    md = out_md.read_text(encoding="utf-8")
    manifest = json.loads((sidecar / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"] == "slides.pdf"
    assert manifest["markdown"] == "slides.md"
    assert manifest["backend"] == "digital"
    assert manifest["model"].startswith("pymupdf-")
    assert len(manifest["images"]) >= 2

    crushed_names = json.loads(crushed_log.read_text(encoding="utf-8"))
    assert crushed_names == [img["file"] for img in manifest["images"]]

    for entry in manifest["images"]:
        assert (sidecar / entry["file"]).is_file()
        assert (sidecar / entry["file"]).stat().st_size > 0
        assert f"(slides.images/{entry['file']})" in md
        assert entry["page"] == 0
        assert entry["bbox"] is not None
        assert entry["bbox_normalized"] is not None
        assert entry["page_dimensions"] == {"width": 595.0, "height": 842.0, "dpi": 72}


def test_digital_backend_stdin_writes_stdin_md(tmp_path):
    pytest.importorskip("pymupdf")
    pdf = tmp_path / "src.pdf"
    make_born_digital_pdf(pdf, include_raster=False, include_vector=False)

    res = run(
        ["-", "-b", "digital", "-o"],
        env=env_without_api_key(tmp_path),
        input=pdf.read_bytes(),
        cwd=tmp_path,
    )
    assert res.returncode == EX_OK, res.stderr
    assert (tmp_path / "stdin.md").is_file()
    assert "Quarterly Report" in (tmp_path / "stdin.md").read_text(encoding="utf-8")


def test_digital_backend_handles_spaces_in_tmpdir_and_output_path(tmp_path):
    pytest.importorskip("pymupdf")
    pdf = tmp_path / "My Report.pdf"
    make_born_digital_pdf(pdf, include_raster=True, include_vector=False)
    spaced_tmp = tmp_path / "tmp with spaces"
    spaced_tmp.mkdir()
    out_md = tmp_path / "My Output.md"

    env = env_without_api_key(tmp_path)
    env["TMPDIR"] = str(spaced_tmp)
    res = run([str(pdf), "-b", "digital", "-o", str(out_md), "--images"], env=env)
    assert res.returncode == EX_OK, res.stderr
    md = out_md.read_text(encoding="utf-8")
    assert "(My%20Output.images/img-0.png)" in md
    assert "None)" not in md
    assert (tmp_path / "My Output.images" / "img-0.png").is_file()


def test_digital_backend_missing_pymupdf_exits_unavailable(tmp_path, monkeypatch):
    mod = load_pdfocr_module()
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    real_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "pymupdf":
            raise ImportError("No module named 'pymupdf'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with pytest.raises(mod.OcrError) as exc_info:
        mod.process_digital(str(pdf))
    assert exc_info.value.code == EX_UNAVAILABLE
    assert "pip install pymupdf" in str(exc_info.value)


# --- Preset (-p / --preset) tests ---


def test_help_lists_all_presets():
    res = run(["--help"])
    assert res.returncode == EX_OK
    assert "--preset" in res.stdout
    for name in ("text", "digital", "ocr", "best"):
        assert name in res.stdout


def test_preset_text_writes_txt_and_allows_output_override(tmp_path):
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext not installed")
    pdf = tmp_path / "memo.pdf"
    make_minimal_pdf(pdf)
    env = env_without_api_key(tmp_path)
    env["PDFOCR_BACKEND"] = "chandra"

    res = run([str(pdf), "-p", "text"], env=env)
    assert res.returncode == EX_OK, res.stderr
    assert "Hello World" in (tmp_path / "memo.txt").read_text(encoding="utf-8")

    custom = tmp_path / "custom.txt"
    res2 = run([str(pdf), "-p", "text", "-o", str(custom)], env=env)
    assert res2.returncode == EX_OK, res2.stderr
    assert "Hello World" in custom.read_text(encoding="utf-8")


def test_preset_digital_writes_md_and_extracts_images(tmp_path):
    pytest.importorskip("pymupdf")
    pdf = tmp_path / "deck.pdf"
    make_born_digital_pdf(pdf, include_raster=True, include_vector=False)
    env = env_without_api_key(tmp_path)
    env["PDFOCR_BACKEND"] = "chandra"

    res = run([str(pdf), "-p", "digital"], env=env)
    assert res.returncode == EX_OK, res.stderr
    assert (tmp_path / "deck.md").is_file()
    assert (tmp_path / "deck.images" / "img-0.png").is_file()
    assert (tmp_path / "deck.images" / "manifest.json").is_file()


def test_preset_ocr_runs_mistral_images_describe_and_supports_overrides(tmp_path):
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    ann_json = json.dumps({
        "image_type": "photo",
        "short_description": "Product photo",
        "summary": "Front view of the device.",
    })
    ocr_response = {
        "model": "mistral-ocr-4-0",
        "pages": [
            {
                "index": 0,
                "markdown": "![img-0.jpeg](img-0.jpeg)",
                "images": [
                    {
                        "id": "img-0.jpeg",
                        "image_base64": base64.b64encode(b"jpg").decode("ascii"),
                        "image_annotation": ann_json,
                    }
                ],
            }
        ],
    }

    server, base_url, state = make_stub_mistral_server(ocr_response)
    try:
        out_md = tmp_path / "custom.md"
        res = run(
            [str(pdf), "-p", "ocr", "--model", "mistral-ocr-4-0", "-o", str(out_md)],
            env=env_with_stub_api(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    req = state["ocr_requests"][0]
    assert req["model"] == "mistral-ocr-4-0"
    assert req["include_image_base64"] is True
    assert "bbox_annotation_format" in req
    md = out_md.read_text(encoding="utf-8")
    assert "![Product photo](custom.images/img-0.jpeg)" in md
    assert "> **[Image (photo)]:** Front view of the device." in md
    assert (tmp_path / "custom.images" / "img-0.jpeg").read_bytes() == b"jpg"


def test_preset_best_runs_chandra_accurate_and_allows_mode_override(tmp_path):
    pdf = tmp_path / "hard.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")

    server, base_url, state = make_stub_datalab_server(
        poll_responses=[
            {
                "status": "complete",
                "success": True,
                "markdown": "![](_page_0_Fig.jpeg)",
                "images": {
                    "_page_0_Fig.jpeg": base64.b64encode(b"fig").decode("ascii"),
                },
            }
        ]
    )
    try:
        res = run([str(pdf), "-p", "best"], env=env_with_datalab(tmp_path, base_url))
        res2 = run(
            [str(pdf), "-p", "best", "--model", "balanced"],
            env=env_with_datalab(tmp_path, base_url),
        )
    finally:
        server.shutdown()

    assert res.returncode == EX_OK, res.stderr
    assert res2.returncode == EX_OK, res2.stderr
    assert state["submits"][0]["fields"]["mode"] == "accurate"
    assert state["submits"][0]["fields"]["disable_image_extraction"] == "false"
    assert state["submits"][0]["fields"]["disable_image_captions"] == "false"
    assert state["submits"][1]["fields"]["mode"] == "balanced"
    assert (tmp_path / "hard-ocr.md").is_file()
    assert (tmp_path / "hard-ocr.images" / "_page_0_Fig.jpeg").read_bytes() == b"fig"


def test_preset_conflicts_rejected(tmp_path):
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    env = env_without_api_key(tmp_path)

    for bad_args in (
        [str(pdf), "-p", "text", "-b", "mistral"],
        [str(pdf), "-p", "text", "--images"],
        [str(pdf), "-p", "ocr", "-f"],
        [str(pdf), "-p", "digital", "--describe"],
        [str(pdf), "-p", "digital", "--model", "foo"],
        [str(pdf), "-p", "best", "--model", "lite"],
    ):
        res = run(bad_args, env=env)
        assert res.returncode == EX_USAGE, f"expected EX_USAGE for {bad_args}, got {res.returncode}: {res.stderr}"


@pytest.mark.skipif(not HAS_REAL_KEY, reason="requires a real MISTRAL_API_KEY in ~/.env")
def test_real_ocr(tmp_path):
    pdf_path = tmp_path / "hello.pdf"
    make_minimal_pdf(pdf_path)
    result = run([str(pdf_path)])
    assert result.returncode == EX_OK
    assert result.stdout.strip() != ""


def test_create_session_only_retries_post_on_429():
    mod = load_pdfocr_module()
    session = mod.create_session()
    retry = session.get_adapter("https://api.mistral.ai").max_retries
    assert retry.is_retry("POST", 429) is True
    for code in (500, 502, 503, 504):
        assert retry.is_retry("POST", code) is False
        assert retry.is_retry("GET", code) is True


def test_http_calls_pass_explicit_timeouts(tmp_path):
    mod = load_pdfocr_module()
    calls = []

    class DummyResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"id": "f1", "url": "https://example.com/u"}

    class DummySession:
        def post(self, *args, **kwargs):
            calls.append(("post", kwargs.get("timeout")))
            return DummyResponse()

        def get(self, *args, **kwargs):
            calls.append(("get", kwargs.get("timeout")))
            return DummyResponse()

        def delete(self, *args, **kwargs):
            calls.append(("delete", kwargs.get("timeout")))
            return DummyResponse()

    pdf = tmp_path / "t.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    sess = DummySession()
    mod.upload_file(str(pdf), sess)
    mod.get_signed_url("f1", sess)
    mod.process_ocr("https://example.com/u", sess)
    mod.delete_file("f1", sess)
    assert len(calls) == 4
    assert all(timeout is not None for _, timeout in calls)


def test_write_outputs_removes_stale_sidecar_when_no_images(tmp_path):
    mod = load_pdfocr_module()
    out_md = tmp_path / "doc.md"
    sidecar = tmp_path / "doc.images"
    sidecar.mkdir()
    (sidecar / "old.png").write_bytes(b"old")

    mod.write_outputs(str(out_md), "new text\n", sidecar_dir=str(sidecar), image_files=[], manifest=None)
    assert out_md.read_text(encoding="utf-8") == "new text\n"
    assert not sidecar.exists()


def test_expand_pdf_args_accepts_literal_brackets(tmp_path):
    mod = load_pdfocr_module()
    lit = tmp_path / "report [final].pdf"
    lit.write_bytes(b"%PDF-1.4\n%%EOF")
    paths, had_failure = mod.expand_pdf_args([str(lit)])
    assert paths == [str(lit)]
    assert had_failure is False


def test_single_quoted_glob_expanding_to_multiple_files_exits_1_on_failure(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4\n%%EOF")
    (tmp_path / "b.pdf").write_bytes(b"%PDF-1.4\n%%EOF")
    env = env_without_api_key(tmp_path)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    pdftotext = fake_bin / "pdftotext"
    pdftotext.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    pdftotext.chmod(0o755)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"

    res = run(["-f", "*.pdf"], env=env, cwd=tmp_path)
    assert res.returncode == 1


@pytest.mark.skipif(not HAS_REAL_KEY, reason="requires a real MISTRAL_API_KEY in ~/.env")
def test_real_ocr_stdin(tmp_path):
    pdf_path = tmp_path / "hello.pdf"
    make_minimal_pdf(pdf_path)
    result = run(["-"], input=pdf_path.read_bytes())
    assert result.returncode == EX_OK
    assert result.stdout.strip() != ""
