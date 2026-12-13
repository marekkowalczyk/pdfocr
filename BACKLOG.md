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

Remaining ideas below are unscoped — not yet committed to, just captured for
future consideration.

## Milestone: OCR model

### `--model` flag to override the hardcoded model

`process_ocr` hardcodes `"model": "mistral-ocr-latest"`. Mistral publishes
distinct pinned model IDs per OCR version (e.g. `mistral-ocr-4-0+2` for
OCR 4) alongside the rolling `latest` alias. A `--model` flag would let
callers pin a specific version instead of always riding `latest`.

### Opt-in support for OCR 4 annotations / bounding boxes

OCR 4 adds paragraph-level bounding box extraction and structured
annotations (at a higher $5/1000-page tier, vs. $4/1000 standard). Not
needed today, but could be added as an opt-in flag (similar to `--images`)
if a future use case wants structured output instead of plain markdown.

## Milestone: Output quality

### Cache/skip unchanged files

Re-running `pdfocr` on the same file re-uploads and re-OCRs it every
time, at full API cost. A content-hash-based cache (skip or reuse prior
output for an unchanged file) could avoid redundant spend.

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
