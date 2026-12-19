# Next Session

**Released on GitHub as [`v1.6.1`](https://github.com/marekkowalczyk/pdfocr/releases/tag/v1.6.1)** (2026-12-19, pinned in `pdftools` [`v1.1.6`](https://github.com/marekkowalczyk/pdftools/releases/tag/v1.1.6)).

`v1.6.1` keeps the `v1.6.0` multi-backend / preset surface and adds HTTP timeouts, POST retry only on `429`, atomic markdown/sidecar writes, literal glob-like filenames, and a shared `requests.Session` across a batch. pytest excluding `real_ocr`: 66 passed, 5 skipped.

Phase 3A added `hooks/pre-commit` (pytest excluding `real_ocr`) on `cursor/phase-3a-conventions-ab05`. That hook change is unreleased; do not bump `VERSION` until the PR merges and the patch tag is cut.

Next concrete steps when picking back up:
- After the Phase 3A PR merges: patch-bump, tag, and pin `pdfocr` in the next suite BOM.
- On macOS, run `pdftools update && pdftools doctor pdfocr` to pull the pinned release and verify optional dependencies.
- Optionally install PyMuPDF (`~/repos/pdfocr/.venv/bin/pip install pymupdf`, AGPL-3.0) for `-p digital` / `-b digital` and add `DATALAB_API_KEY` to `.env` for `-p best` / `-b chandra`.
- Smoke-test `-p digital`, `-p ocr`, and `-p best` (plus `--crush`) on real documents and compare output quality.
- Revisit the standalone `manifest.json` VLM enricher in `BACKLOG.md` if native `--describe` annotations need richer figure descriptions or structured SVG/Mermaid reconstructions.
- Review the 2026-12-16 downstream ingestion field notes in `BACKLOG.md` when scoping `v1.7.0`. Phase 3B lists `--pages` and `-j`/`--jobs`.

## System note

Shebang is `#!/usr/bin/env python3` — the script re-execs itself under this
project's own `.venv/bin/python3` (see `CLAUDE.md`). Do not hardcode an
absolute interpreter path in the shebang.
