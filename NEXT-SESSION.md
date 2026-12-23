# Next Session

**Published release is [`v1.6.2`](https://github.com/marekkowalczyk/pdfocr/releases/tag/v1.6.2).** Suite [`v1.1.6`](https://github.com/marekkowalczyk/pdftools/releases/tag/v1.1.6) still pins `v1.6.1` until the `v1.1.7` BOM merges.

Phase 3A added `hooks/pre-commit` (pytest excluding `real_ocr`) and `hooks/install.sh`. `v1.6.2` is tagged and published.

Next concrete steps when picking back up:
- Suite pin for `v1.6.2` is in [pdftools #24](https://github.com/marekkowalczyk/pdftools/pull/24). After that BOM merges and is tagged, update this file's suite pin. Do not start Phase 3B until that pin lands.
- On macOS, run `pdftools update && pdftools doctor pdfocr` to pull the pinned release and verify optional dependencies.
- Optionally install PyMuPDF (`~/repos/pdfocr/.venv/bin/pip install pymupdf`, AGPL-3.0) for `-p digital` / `-b digital` and add `DATALAB_API_KEY` to `.env` for `-p best` / `-b chandra`.
- Smoke-test `-p digital`, `-p ocr`, and `-p best` (plus `--crush`) on real documents and compare output quality.
- Revisit the standalone `manifest.json` VLM enricher in `BACKLOG.md` if native `--describe` annotations need richer figure descriptions or structured SVG/Mermaid reconstructions.
- Review the 2026-12-16 downstream ingestion field notes in `BACKLOG.md` when scoping `v1.7.0`. Phase 3B lists `--pages` and `-j`/`--jobs`.

## System note

Shebang is `#!/usr/bin/env python3` — the script re-execs itself under this
project's own `.venv/bin/python3` (see `CLAUDE.md`). Do not hardcode an
absolute interpreter path in the shebang.
