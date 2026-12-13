# Next Session

**Merged to `master` as v1.4.0** (PR #3, 2026-12-13; not yet tagged/released on GitHub).

v1.4.0 fixes `--images` to materialize decoded images into a sibling
`<output-stem>.images/` directory with a bounding-box `manifest.json` (pixel +
normalized `[0, 1]` coordinates and `page_dimensions`), rewrites Markdown image
links to point into that directory, requires `-o`, and adds an opt-in `--crush`
flag to run `imgcrush` (`--no-backup --no-cache --quiet`) on extracted images
before replacing the sidecar directory.

Next concrete steps when picking back up:
- Tag and publish the `v1.4.0` GitHub Release (and update the `pdftools` BOM pin if ready).
- Optionally run a real-book smoke test (`pdfocr book.pdf -o --images --crush`) and inspect `imgcrush --dry-run` savings on Mistral's JPEG crops.
- If exploring a second OCR backend, see the 2026-12-13 alternatives survey in `BACKLOG.md` (shortlist: Datalab `Convert` balanced/accurate, LandingAI `DPT-3`, or local MinerU 2.5-Pro / Chandra OCR 2) and run 10–20 hard PDFs side by side before scoping `--backend`.

## System note

Shebang is `#!/usr/bin/env python3` — the script re-execs itself under this
project's own `.venv/bin/python3` (see `CLAUDE.md`). Do not hardcode an
absolute interpreter path in the shebang.
