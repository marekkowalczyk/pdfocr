# Backlog

Unix citizenship milestone implemented as of 2026-07-21 (sysexits-style exit
codes, 128+signum on signal exit, stdin/batch input support).

Fast text-layer path (`-f`/`--fast`, via `pdftotext`) shipped in v1.3.0
(2026-07-24). This is a deliberately dumb, opt-in pass-through with no quality
check — it is *not* the automatic "skip OCR when the text layer is good"
idea, which would need a garbage-detection heuristic and remains unscoped.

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

## Milestone: Images

Motivated by a downstream ingestion of a 317-page scanned book (Jaques,
*Requisite Organization*) in 2026-08. The OCR markdown for that book contains
316 `![img-N.jpeg]` references and not one image file, which is the state
`--images` leaves you in today.

### `--images` throws away what it pays for

`process_ocr` sets `"include_image_base64": include_images`, so passing
`--images` makes the API return each page's images as base64. `process_pdf`
then does `"\n".join(page.get("markdown", "") for page in pages)` — it keeps
the markdown and drops `page["images"]` entirely. The markdown it keeps still
contains the `![img-0.jpeg](img-0.jpeg)` references the API wrote, so the flag
currently produces a document full of links to files that were never created.

Net effect today: `--images` inflates the response payload and delivers
nothing. Worth treating as a bug rather than a missing feature — the data
arrives and is discarded.

### Write the images out as a sidecar directory

The obvious fix: for `foo.pdf` → `foo-ocr.md`, materialize the images into
`foo-ocr.images/` (or similar), decoding `image_base64` per entry and naming
each file by its response `id` so the existing `![img-N.jpeg]` references
resolve without rewriting them. If the markdown paths do need a prefix, rewrite
them at assembly time rather than making the caller do it.

Decisions to settle if this gets scoped: whether the sidecar is opt-in
(`--images` alone) or needs its own flag; what happens on stdin input, where
there is no input filename to derive a directory from; and whether an existing
sidecar directory is overwritten, merged, or refused.

### Emit per-image bounding boxes as a manifest

Worth checking whether the standard OCR response's image entries already carry
page-relative coordinates — if they do, a small JSON manifest (image id → page,
bbox, sequence) alongside the sidecar directory costs nothing extra and is the
single most useful thing this tool could hand a downstream consumer. It is a
different question from the OCR 4 *annotations* item above, which is about
paragraph-level boxes at a higher price tier; this is about what already comes
back with the images.

### Why this matters: the crop-detection trap

Recorded because it is the failure this milestone prevents, and it is not
obvious from inside the tool.

When `pdfocr` emits references without files, the downstream consumer has to
recover the figures itself, and the only available move is to detect figure
regions on rendered page images and crop them. That was tried on the Jaques
book and it failed in both directions: one crop was a decorative grey banner
while the actual diagram on that page — a load-bearing stratified-systems
chart — was never extracted at all; another was a single row sliced out of a
four-row org chart, which reads as a successful extraction and is worse than
nothing. Five figures in that book, including two of its most-cited exhibits,
were invisible to both the OCR markdown and the crop inventory.

The point for this tool: the OCR service has already done the region detection
and is handing the result back. Discarding it forces every consumer to redo
that work from pixels, worse. Writing the files out is the cheap fix; the bbox
manifest is what makes re-deriving position unnecessary too.

### Related: prefer native page extraction over re-rendering

Not a `pdfocr` change, but it belongs with the above. When a consumer does need
page images, `pdfimages` pulls the page bitmap the PDF actually stores, while
`pdftoppm -r N` re-rasterizes at a fixed resolution. On the Jaques scan those
differ in both directions: 58 figure pages are 600 ppi bitonal (a 300 dpi
render halves them) and 77 are 100–150 ppi RGB (a 300 dpi render interpolates
them). Mixed-mode scans like this are normal — the scanner switched modes for
graphics pages, and the split fell almost exactly on the prose/figure boundary.

Two gotchas if this is ever automated: RGB pages emit a soft mask as a separate
image object, so a naive `pdfimages` run reports roughly 1.5 objects per page
and the masks look like phantom figures; and per-page ppi is worth recording in
any output, because it is what later distinguishes "the scan is bad" from "the
original print is dense".
