# pdfocr

Extract text from PDFs using the Mistral OCR API. Outputs Markdown.

## Installation

Requires Python 3. Set up the project-local virtual environment (the script
re-execs itself into it automatically, so no manual activation is needed):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # or requirements-dev.txt to also run tests
```

Symlink the script somewhere on your PATH:

```bash
ln -s /path/to/pdfocr /usr/local/bin/pdfocr
```

## Configuration

Set `MISTRAL_API_KEY` in `~/.env` (global) or a `.env` in the working directory. See `.env.example`.

## Usage

```bash
pdfocr input.pdf              # output to stdout
pdfocr input.pdf -o           # output to input-ocr.md (auto-derived)
pdfocr input.pdf -o out.md    # output to specific file
pdfocr input.pdf -v           # verbose progress output
pdfocr input.pdf -q           # suppress all output except errors
pdfocr input.pdf -o --images  # extract images + manifest.json alongside Markdown
pdfocr input.pdf -o --images --crush  # also compress extracted images via imgcrush
pdfocr input.pdf -f           # fast: extract the embedded text layer, no OCR (see below)
pdfocr a.pdf b.pdf -o         # batch: process multiple files, each auto-derived
pdfocr - < input.pdf          # read a single PDF from stdin
pdfocr -V                     # print version and exit (also --version)
```

### Images (`--images`)

Pass `--images` together with `-o` (either auto-derived `-o` or explicit `-o out.md`)
to save the images detected by Mistral OCR instead of leaving dangling
`![img-N.jpeg](img-N.jpeg)` placeholders in the Markdown:

- Decoded image files are written to a sibling `<output-stem>.images/` directory
  (for example `input-ocr.md` → `input-ocr.images/`, `out.md` → `out.images/`,
  `stdin-ocr.md` → `stdin-ocr.images/`). Re-running replaces an existing sidecar
  directory cleanly so stale files don't linger.
- Image links in the Markdown are rewritten to relative paths pointing into the
  sidecar directory (e.g. `![img-0.jpeg](input-ocr.images/img-0.jpeg)`).
- A `manifest.json` file is written inside the sidecar directory recording each
  image's `id`, `file`, 0-indexed `page`, document-order `sequence`, pixel `bbox`
  (`top_left_x`, `top_left_y`, `bottom_right_x`, `bottom_right_y`), normalized
  `[0, 1]` `bbox_normalized` (`x0`, `y0`, `x1`, `y1`), and `page_dimensions`
  (`width`, `height`, `dpi`).
- If the OCR response contains no images, no empty sidecar directory is created.
- `--images` requires `-o` (exit 64 otherwise) and cannot be combined with `-f`.
- Pass `--crush` alongside `--images` to run
  [`imgcrush`](https://github.com/marekkowalczyk/imgcrush)
  (`--no-backup --no-cache --quiet`) on the extracted image files before moving
  the sidecar directory into place. `imgcrush` is an optional runtime dependency
  — if it is not on `PATH`, `--crush` exits 69 (`EX_UNAVAILABLE`) before calling
  the OCR API.

### Fast mode (`-f` / `--fast`)

For PDFs that already carry a good embedded text layer (born-digital exports,
not scans), `-f` skips the OCR API entirely and extracts text with
[`pdftotext`](https://poppler.freedesktop.org/) instead. This is free, offline,
and instant — but produces **plain `.txt`, not Markdown**, with no table or
heading reconstruction, and no quality check. You decide when a PDF's text
layer is trustworthy; there's no automatic fallback to OCR.

- Auto-derived output is `input.txt` (no `-ocr` marker, since no OCR happens).
- No `MISTRAL_API_KEY` is required.
- Requires the `pdftotext` binary (`brew install poppler`, or your distro's
  poppler-utils package).

Exit codes follow `sysexits.h` conventions (0 success, 64 usage error, 66 input
file missing, 69 network/API unavailable, 73 can't write output, 76 bad API
response, 78 missing API key), so calling scripts can branch on failure type.
When multiple files are given, a per-file failure doesn't stop the batch; the
overall exit code is 1 if any file failed.

## How it works

1. Uploads the PDF to Mistral's `/v1/files` endpoint
2. Retrieves a signed URL for the uploaded file
3. Calls `/v1/ocr` with that URL (model: `mistral-ocr-latest`)
4. Concatenates per-page Markdown output
5. Deletes the uploaded file from Mistral's servers

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/
```

Tests invoke the script as a subprocess and check exit codes/output. The two
real-network tests (`test_real_ocr`, `test_real_ocr_stdin`) are skipped
automatically if `~/.env` doesn't exist, and cost a small amount ($4/1000
pages) each time they run.

## License

MIT — see [LICENSE](LICENSE).
