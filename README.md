# pdfocr

Extract text from PDFs as Markdown using Mistral OCR (default), Datalab Chandra, or local PyMuPDF born-digital extraction.

## Installation

Requires Python 3. Set up the project-local virtual environment (the script
re-execs itself into it automatically, so no manual activation is needed):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # or requirements-dev.txt to also run tests
```

Optional runtime dependencies:
- **Born-digital Markdown + image extraction (`--backend digital`):** `.venv/bin/pip install pymupdf` (note: PyMuPDF is AGPL-3.0).
- **Fast plain-text extraction (`-f` / `--fast`):** `pdftotext` (`brew install poppler` or `poppler-utils`).
- **Image compression (`--crush`):** [`imgcrush`](https://github.com/marekkowalczyk/imgcrush).

Symlink the script somewhere on your PATH:

```bash
ln -s /path/to/pdfocr /usr/local/bin/pdfocr
```

## Configuration

Set keys in `~/.env` (global) or a `.env` in the working directory. See `.env.example`:
- `MISTRAL_API_KEY` — required for the default `mistral` backend.
- `DATALAB_API_KEY` — required for `--backend chandra` (Datalab Convert API).
- `PDFOCR_BACKEND` — optional default backend (`mistral`, `chandra`, or `digital`).

## Usage

### Which preset should I use? (`-p` / `--preset`)

Presets bundle common flag combinations for everyday use cases. Any explicit flag
(such as `-o custom.md`, `--model balanced`, or `--crush`) overrides or extends the preset:

| What you have / want | Command | Expands to | Output |
| --- | --- | --- | --- |
| Clean digital PDF, just want raw plain text fast (free, offline) | `pdfocr doc.pdf -p text` | `-f -o` | `doc.txt` |
| Born-digital PDF (Word/Docs/slides/papers) -> Markdown + figures (free, offline) | `pdfocr doc.pdf -p digital` | `-b digital -o --images` | `doc.md` (+ `doc.images/` if any) |
| Standard scanned PDF -> LLM-ready Markdown with figures saved & described | `pdfocr scan.pdf -p ocr` | `-b mistral -o --images --describe` | `scan-ocr.md` (+ `scan-ocr.images/`) |
| Hard scan, handwriting, or dense forms/tables -> highest accuracy + figures & captions | `pdfocr scan.pdf -p best` | `-b chandra -o --images --describe` | `scan-ocr.md` (+ `scan-ocr.images/`) |

Common add-ons on top of any preset:
- Add `--crush` to compress extracted images with `imgcrush` (`pdfocr book.pdf -p ocr --crush`).
- Add `-o out.md` to choose an explicit output filename (`pdfocr doc.pdf -p digital -o notes.md`).
- Add `--model balanced` with `-p best` to trade top accuracy for lower Datalab cost (`pdfocr scan.pdf -p best --model balanced`).
- Pass `-v` to see the exact expanded flags logged at debug level.

### Individual flags & examples

```bash
pdfocr input.pdf                      # Mistral OCR to stdout (default)
pdfocr input.pdf -o                   # output to input-ocr.md (auto-derived)
pdfocr input.pdf -o out.md            # output to specific file
pdfocr input.pdf --model mistral-ocr-4-0  # pin a specific Mistral OCR model
pdfocr input.pdf -b chandra -o --images   # Datalab Chandra OCR (accurate mode) + images
pdfocr input.pdf -b chandra --model balanced -o  # Datalab balanced mode
pdfocr input.pdf -b digital -o --images   # fast local born-digital Markdown + images (input.md)
pdfocr input.pdf -o --images --describe   # extract images + inline verbal descriptions for LLMs
pdfocr input.pdf -o --images --crush  # compress extracted images via imgcrush
pdfocr input.pdf -f                   # fast: embedded text layer via pdftotext (plain .txt)
pdfocr a.pdf b.pdf -o                 # batch: process multiple files, each auto-derived
pdfocr - < input.pdf                  # read a single PDF from stdin
pdfocr -v                             # verbose progress output
pdfocr -q                             # suppress all output except errors
pdfocr -V                             # print version and exit (also --version)
```

### Backends (`-b` / `--backend` and `--model`)

- `mistral` *(default)* — Mistral OCR API (`mistral-ocr-latest`, overridable via `--model`). Extracts Markdown, tables, cropped images + pixel/normalized bounding boxes (`--images`), and inline verbal image descriptions (`--describe` via `bbox_annotation_format`).
- `chandra` — Datalab Convert API (`POST /api/v1/convert`, powered by Chandra). Uses `accurate` mode by default; override via `--model` (`accurate`, `balanced`, `fast`, or `lite`). Supports `--images` and `--describe` (Datalab image captions), except in `lite` mode.
- `digital` — Local, offline born-digital PDF-to-Markdown via PyMuPDF (no API key required). Auto-derived output is `input.md` (no `-ocr` marker, since no OCR happens). Supports `--images` (captures both embedded rasters and vector diagrams into `<output>.images/` with bounding-box `manifest.json`) and `--crush`.

### Images (`--images`) and Descriptions (`--describe`)

Pass `--images` together with `-o` (either auto-derived `-o` or explicit `-o out.md`)
to save extracted images into a uniform sidecar directory across `mistral`, `chandra`, and `digital`:

- Decoded image files are written to a sibling `<output-stem>.images/` directory
  (for example `input-ocr.md` → `input-ocr.images/`, `input.md` → `input.images/`,
  `out.md` → `out.images/`, `stdin-ocr.md` → `stdin-ocr.images/`). Re-running replaces
  an existing sidecar directory cleanly so stale files don't linger.
- Image links in the Markdown are rewritten to relative paths pointing into the
  sidecar directory (e.g. `![img-0.jpeg](input-ocr.images/img-0.jpeg)`).
- A `manifest.json` file is written inside the sidecar directory recording `source`,
  `markdown`, `backend`, `model`, and per-image metadata (`id`, `file`, 0-indexed `page`,
  document-order `sequence`, pixel `bbox`, normalized `[0, 1]` `bbox_normalized`,
  `page_dimensions`, and `annotation` when present).
- If no images are extracted, no empty sidecar directory is created.
- `--images` requires `-o` (exit 64 otherwise) and cannot be combined with `-f` or `--backend chandra --model lite`.
- Pass `--describe` on `mistral` or `chandra` to include verbal descriptions of images in the Markdown so downstream text-only LLMs understand figures. On `mistral`, this sends `bbox_annotation_format` in the same `/v1/ocr` request, writes the parsed annotation into `manifest.json`, and inserts a `> **[Image (...)]:** ...` blockquote beneath each image link (works with or without `--images`). On `chandra`, it enables Datalab's synthetic image captions (`disable_image_captions=false`).
- Pass `--crush` alongside `--images` to run
  [`imgcrush`](https://github.com/marekkowalczyk/imgcrush)
  (`--no-backup --no-cache --quiet`) on the extracted image files before moving
  the sidecar directory into place. `imgcrush` is an optional runtime dependency
  — if it is not on `PATH`, `--crush` exits 69 (`EX_UNAVAILABLE`) before calling
  any backend.

### Fast mode (`-f` / `--fast`)

For PDFs that already carry a good embedded text layer (born-digital exports,
not scans), `-f` skips the OCR API entirely and extracts text with
[`pdftotext`](https://poppler.freedesktop.org/) instead. This is free, offline,
and instant — but produces **plain `.txt`, not Markdown**, with no table or
heading reconstruction, no image extraction, and no quality check. Use
`--backend digital` when you want born-digital **Markdown + images**.

- Auto-derived output is `input.txt` (no `-ocr` marker, since no OCR happens).
- No API key is required (and `PDFOCR_BACKEND` is ignored when `-f` is given).
- Requires the `pdftotext` binary (`brew install poppler`, or your distro's
  poppler-utils package).

Exit codes follow `sysexits.h` conventions (0 success, 64 usage error, 66 input
file missing, 69 network/API/tool unavailable, 73 can't write output, 76 bad API
response, 78 missing API key or invalid config), so calling scripts can branch on
failure type. When multiple files are given, a per-file failure doesn't stop the
batch; the overall exit code is 1 if any file failed.

## How it works

- **Mistral (`mistral`):** uploads the PDF to `/v1/files`, retrieves a signed URL, calls `/v1/ocr` (optionally with `include_image_base64` and `bbox_annotation_format`), concatenates per-page Markdown, and deletes the remote file.
- **Datalab (`chandra`):** submits the PDF to `/api/v1/convert`, polls `request_check_url` until complete (downloading signed `result_url` without auth headers when returned), and rewrites extracted image links into the sidecar directory.
- **Born-digital (`digital`):** converts the PDF locally via PyMuPDF `Document.to_markdown(use_ocr=False)`, collecting embedded rasters and clustered vector graphics into `<output>.images/` with bounding boxes.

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
