# Backlog

Unix citizenship milestone implemented as of 2026-07-21 (sysexits-style exit
codes, 128+signum on signal exit, stdin/batch input support).

Fast text-layer path (`-f`/`--fast`, via `pdftotext`) shipped in v1.3.0
(2026-07-24). This is a deliberately dumb, opt-in pass-through with no quality
check — it is *not* the automatic "skip OCR when the text layer is good"
idea, which would need a garbage-detection heuristic and remains unscoped.

Images sidecar + bounding-box manifest (`--images` with `-o`, plus optional
`--crush` via `imgcrush`) shipped in v1.4.0 (2026-12-13): decodes
`image_base64` into `<output-stem>.images/`, rewrites Markdown image links to
point there, writes `manifest.json` with per-image pixel/normalized bounding
boxes and page dimensions, requires `-o`, and replaces existing sidecar
directories cleanly on re-run.

Pluggable backends (`-b`/`--backend`: `mistral`, `chandra`, `digital`),
`--model` override, and `--describe` verbal image descriptions shipped in
v1.5.0 (2026-12-13): adds Datalab Convert/Chandra (`--backend chandra`), fast
local born-digital Markdown + raster/vector image extraction via optional
PyMuPDF (`--backend digital`), `PDFOCR_BACKEND` env default, `--model`
override for Mistral model IDs and Datalab modes, and `--describe` for inline
LLM-readable image descriptions (Mistral `bbox_annotation_format` and Datalab
captions).

Remaining ideas below are unscoped — not yet committed to, just captured for
future consideration.

## Milestone: Image enrichment (post-processor over `manifest.json`)

### Standalone `manifest.json` enricher (descriptions, Mermaid, tables, SVG)

Now that `mistral`, `chandra`, and `digital` all emit a uniform
`<output>.images/` sidecar + `manifest.json`, build a composable post-processor
(or opt-in stage) that works on **any** extracted images — including
born-digital images from `--backend digital`:
- Classifies each image (`photo`, `chart`, `diagram`, `logo`, `illustration`)
  and skips tiny decorative logos.
- Emits the most LLM-readable representation by type: Markdown data tables +
  trend summaries for charts/plots, Mermaid (or SVG when scalable human visuals
  are wanted) for simple diagrams/flowcharts, and detailed verbal descriptions
  for photos/illustrations.
- Optionally extracts true native PDF vector paths (`page.get_drawings()` /
  cropped SVG) for born-digital vector figures without VLM redrawing.

*Field validation (2026-12-16):* This remains the highest-ROI next milestone.
On exhibit-heavy born-digital books, plain `pdftotext` dropped all structured
tables (`0` Markdown tables) while full-book cloud OCR recovered >1,200 Markdown
table lines and 60+ figure descriptions — showing how much value an offline
`--backend digital` pass plus selective `manifest.json` VLM enrichment would
unlock without paying for full-book cloud OCR.

## Milestone: OCR model

### Opt-in support for OCR 4 block-level / document annotations

OCR 4 also supports `include_blocks` (paragraph-level bounding boxes with
structural labels) and `document_annotation_format` (whole-document structured
JSON extraction). `--describe` covers per-image `bbox_annotation_format`; whole-
document or block-level structured output can be added if a downstream use case
needs it.

### Pluggable `--backend` / alternative OCR models (research snapshot: 2026-12-13)

Baseline: Mistral OCR 4.1 (`mistral-ocr-latest`) costs $4 / 1,000 pages
($2 batch), scores ~89.2–89.5 on OmniParseBench (text ~82.6–82.8, tables
~91.3–91.9, layout ~93.8), and returns image crops + pixel bounding boxes
(`top_left_x/y`, `bottom_right_x/y`) plus `page.dimensions` on standard calls.

#### Hosted APIs (drop-in candidates)

- **Datalab (`Convert` API, powered by Chandra 2.6)** — strongest overall
  accuracy/cost upgrade. Leads OmniParseBench at 94.1–94.4 (`accurate`) and
  92.6–93.4 (`balanced`) with a large lead over Mistral on plain text (~90–92
  vs. ~83) and degraded scans. List pricing: $4 / 1,000 pages (`balanced`) or
  $10 / 1,000 (`accurate`); 25% cheaper with data-sharing enabled ($3 / $7.50).
  `balanced` cross-checks against the PDF text layer; supports Markdown,
  cropped images, and block bounding boxes.
- **LandingAI (`ADE` / `DPT-3`)** — strongest for diagram- and chart-heavy
  books. Classifies figures (`CHART`, `FLOWCHART`, `DIAGRAM`, `ILLUSTRATION`,
  `PHOTOGRAPH`), transcribes text inside diagrams, converts charts to HTML
  tables, and returns resolution-independent normalized `[0, 1]` bounding boxes
  mapped to Markdown character offsets. ~$5.50 / 1,000 pages (`DPT-3 Verity`,
  Standard) to ~$15 / 1,000 (`DPT-3 Pro`, Standard).
- **Reducto (`r-1 Parse`)** — strong on dense tables, forms, and typed block
  metadata (`Title`, `Table`, `Figure`, etc.) with normalized bounding boxes,
  per-block confidence, and cropped figure `image_url` assets
  (`return_images=["figure"]`). ~90.2–90.8 on OmniParseBench (95.8 layout).
  $10 / 1,000 pages (`r-1 Parse`) or $1 / 1,000 (`r-1 mini Parse`), 20% off
  batch.
- **LlamaParse** — `Agentic Plus` scores ~90.4 on OmniParseBench at $37.50 /
  1,000 pages pay-as-you-go ($15 `Agentic`, $4.50 `Cost-effective`); mainly
  useful if already on LlamaCloud.

#### Frontier multimodal LLMs

- **Gemini (`Gemini 3.8 Flash`, `Gemini 4`)** — highest ceiling on messy pages,
  handwriting, and visual chart interpretation (~92.2–92.9 for 3.8 Flash;
  ~95.3–95.5 for Gemini 4 with retry on OmniParseBench), but ~$37–$50+ / 1,000
  pages, slower on 300-page books, and no native cropped figure extraction
  without a separate layout pass. Best reserved as a selective fallback for the
  hardest pages.

#### Local / open-weight models (free per page, private)

- **PaddleOCR-VL-1.8 (0.9B, Apache-2.0)** — #1 on OmniDocBench v1.6 (97.43),
  ~2–3 GB VRAM, fast, 100+ languages, strong on tables/math; weaker on degraded
  old English scans than English-scan specialists.
- **MinerU 2.5-Pro (1.2B)** — 95.75 on OmniDocBench v1.6; ships as a full
  PDF-to-Markdown CLI/pipeline that automatically extracts cropped figure
  images and layout JSON (review license terms before commercial use).
- **Chandra OCR 2 (4.5B–5.3B)** — top open-weight model on OmniParseBench
  (90.0–90.1, above Mistral OCR 4.1) and strong on old English scans, forms,
  and handwriting (85.8 on olmOCR-Bench). Weights use a modified OpenRAIL-M
  license (free for personal/research use and orgs under $2M revenue/funding).
- **LightOnOCR-3 (0.8B–4B, Apache-2.0)** and **OXR-1.0 (1.3B–1.5B)** — strong
  on hard English scans and math (86.3 and 87.8 self-reported on olmOCR-Bench;
  OXR-1.0 also 97.03 on OmniDocBench v1.6, custom paid threshold above $2M).
- **Docling (MIT)** — CPU-friendly local pipeline with CLI, bounding boxes, and
  broad format support (PDF, DOCX, PPTX); lower accuracy on rough scans than
  VLM parsers above.

#### Evaluation caveat & shortlist

OmniDocBench (OpenDataLab), OmniParseBench (Datalab), and olmOCR-Bench (Ai2)
are each run by a lab shipping a competing model, and rankings shift sharply by
document distribution. Before building a `--backend` switch, run 10–20 hard
real PDFs (dense charts + mixed-resolution scans) side by side through:

1. **Datalab `Convert` (`balanced` / `accurate`)** as the best single API
   replacement for Mistral.
2. **LandingAI `DPT-3`** (or **Reducto `r-1 Parse`**) if chart/diagram
   transcription and grounding are the main bottleneck.
3. **MinerU 2.5-Pro** or **Chandra OCR 2** if moving to local GPU inference.

## Milestone: Output quality

### Cache/skip unchanged files & always-available provenance (`--manifest`)

Re-running `pdfocr` on the same file re-uploads and re-OCRs it every
time, at full API cost (downstream ingestion workflows have already hit
duplicate full-book re-OCR runs on unchanged PDFs). Two related upgrades:
- A content-hash-based cache (`sha256` of input PDF + backend + model + flags)
  to skip or reuse prior output for unchanged files.
- Allow `--manifest` even when `--images` is not passed (or when zero images
  are extracted), recording input `sha256`, page count, `pdfocr` version,
  backend, model, and extracted word count. This gives downstream consumers
  machine-readable provenance and enables automated word-retention baselines
  without writing image sidecars.

## Milestone: Triage, slicing, and text-only workflows (field notes: 2026-12-16)

Lessons distilled from heavy downstream PDF ingestion (born-digital books,
scanned books, slide decks, and text-only Markdown knowledge libraries). Listed
roughly in priority order after the `manifest.json` enricher above.

### 1. Read-only `--triage` / `--probe` mode (advisory, never silent auto-routing)

Downstream users currently shell out manually to `pdfinfo` + `pdftotext` before
picking a preset, and naive 2-page probes still misclassify real PDFs:
- **Blank opening pages:** Calibre-converted ebooks often have cover/blank
  pages on pp. 1–3 with usable text starting around p. 4.
- **Corrupted embedded text layers:** Scanner-generated PDFs (e.g. ScanSnap)
  often embed an OCR text layer whose word spacing is broken — "has text" is
  true, but the text layer is unusable.
- **Exhibit-heavy born-digital PDFs:** Clean embedded text can coexist with
  dozens of vector diagrams and multi-column tables that plain text extraction
  flattens away.
- **Mixed-mode scans:** Scanners frequently emit 600 ppi bitonal figure pages
  alongside 100–150 ppi RGB prose pages with soft masks (see reference note
  below).

Add a fast, offline `pdfocr --triage [--json] input.pdf` (using `pymupdf` /
`pdfinfo` when available) that samples opening + mid-document pages and reports:
page count, creator/producer, tagged status, embedded text density, a basic
space-corruption signal, raster/vector graphic counts, per-page PPI + soft-mask
counts, and a **suggested preset** (`-p text`, `-p digital`, `-p ocr`, or
`-p best`). Keep backend selection explicit — never auto-switch silently.

### 2. Clean text-only `--describe` output + `--images-dir DIR`

- In `_rewrite_markdown_image_links()`, running `--describe` *without*
  `--images` currently leaves raw broken links (`![...](img-0.jpeg)`) above
  each `> **[Image (...)]:**` blockquote. Downstream text-only Markdown
  consumers end up manually stripping 60+ dead local links per book. When
  `--images` is omitted (or behind an explicit `--strip-image-links` flag),
  replace the dangling image link cleanly with the description blockquote alone.
- Add `--images-dir DIR` so callers can write `-o` Markdown to one path while
  keeping `<stem>.images/` and `manifest.json` in a separate staging directory
  (e.g. `/tmp`) outside a text-only git repo.

### 3. Opt-in `--page-markers` (`<!-- page N -->`)

Both `assemble_ocr_output()` and `process_digital()` already iterate page by
page with `page_idx` available, then discard page boundaries via
`"\n".join(assembled_pages)`. Downstream visual spot-checks (`pdftoppm -f N -l N`)
and print-page verification constantly need to map a Markdown passage or figure
back to its 1-indexed PDF page number. An opt-in `--page-markers` flag (off by
default) solves this cheaply without changing default output.

### 4. Page-range selection (`--pages 16-18,22`)

`pdfocr` currently always processes the entire PDF. Adding `--pages` unlocks:
- Cheap 2–3 page trials before paying to OCR a 300-page book.
- Targeted figure/table spot-checks without re-running the whole file.
- Selective escalation: run `-p digital` on a mostly born-digital book and
  escalate only the dense-table or scanned-plate pages to `-p best` (`chandra`).

### 5. Distinguish auth/billing HTTP errors (401/402) from transient 429/5xx + optional `--backend tesseract`

- `create_session()` retries `429, 500, 502, 503, 504`, but all HTTP failures
  currently collapse to `EX_UNAVAILABLE` (`69`). Distinguishing non-retryable
  auth/billing errors (e.g., HTTP `401`/`402` when API credits run out —
  exiting `EX_CONFIG` `78` or a dedicated code with a hint toward `--backend
  chandra` / `--backend digital`) from transient rate-limit/server errors
  (`EX_TEMPFAIL` `75`) lets calling scripts branch cleanly between "retry later"
  and "switch backend / top up credits."
- Consider an optional `--backend tesseract` (same zero-core-dep pattern as
  `-f`/`pdftotext` and `pymupdf`) wrapping `pdftoppm -png -r 300` + `tesseract
  --psm 6` (with safe relative/cwd paths to avoid Leptonica's absolute-PNG-path
  bug) as a tested offline fallback when cloud OCR is unavailable or exhausted.

## Small papercuts to fix

- **`load_dotenv()` vs. `README.md`:** `README.md` states that keys are read
  from `~/.env` or "a `.env` in the working directory," while `pdfocr` calls
  bare `load_dotenv()` (which searches upward from the script's real file path,
  as noted in `CLAUDE.md`). Switch to `load_dotenv(find_dotenv(usecwd=True))`
  (or align the README explicitly) so code and docs agree, and update
  `no_real_dotenv` in `tests/test_pdfocr.py` accordingly.
- **Optional `--layout` for `-f`/`--fast`:** `extract_text_layer()` runs
  `pdftotext -enc UTF-8` without `-layout`, which collapses tables and
  multi-column pages. An opt-in `--layout` flag for `-f` preserves column
  alignment when plain `.txt` is specifically wanted.

## Design boundaries (explicit non-goals)

Keep `pdfocr` small, predictable, and Unix-friendly by keeping these **out** of
the tool:

- **No book-specific prose cleanup heuristics:** Do not add automatic stripping
  of running headers/footers, bare page numbers, lone chapter plates, spaced
  section numbers (e.g. InDesign `2 .1`), FrameMaker de-kerning, TOC heading
  recovery, or hard-wrap joining. Field experience across multiple long books
  showed these heuristics are brittle and silently over-delete real structure
  (forewords, glossaries, chapter openings). Keep `pdfocr` faithful to the
  extracted output and leave cleanup to downstream passes.
- **No silent automatic backend switching:** A clean text layer does not prove
  plain extraction is right (exhibit-heavy born-digital PDFs still lose tables
  and figures). Report signals via `--triage`; keep backend choice explicit.
- **No downstream library policy:** Frontmatter schemas, confidentiality
  registers, quotation verification, and knowledge-graph rules belong in
  downstream consumers and skills, not in a general-purpose PDF CLI.

## Reference: native page extraction vs. re-rendering

(Related to the Images milestone shipped in v1.4.0 — kept here as downstream
context; not a `pdfocr` change.)

When a consumer does need page images, `pdfimages` pulls the page bitmap the PDF
actually stores, while `pdftoppm -r N` re-rasterizes at a fixed resolution. On
the Jaques scan those differ in both directions: 58 figure pages are 600 ppi
bitonal (a 300 dpi render halves them) and 77 are 100–150 ppi RGB (a 300 dpi
render interpolates them). Mixed-mode scans like this are normal — the scanner
switched modes for graphics pages, and the split fell almost exactly on the
prose/figure boundary.

Two gotchas if this is ever automated: RGB pages emit a soft mask as a separate
image object, so a naive `pdfimages` run reports roughly 1.5 objects per page
and the masks look like phantom figures; and per-page ppi is worth recording in
any output, because it is what later distinguishes "the scan is bad" from "the
original print is dense".
