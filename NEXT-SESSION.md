# Next Session

**Released on GitHub as [`v1.6.0`](https://github.com/marekkowalczyk/pdfocr/releases/tag/v1.6.0)** (2026-12-13, pinned in `pdftools` [`v1.1.4`](https://github.com/marekkowalczyk/pdftools/releases/tag/v1.1.4)).

`v1.6.0` ships multi-backend extraction (`-b`/`--backend mistral|chandra|digital`, `--model`), inline figure descriptions (`--describe`), sidecar `<output-stem>.images/` + `manifest.json` + `--crush`, and one-flag use-case presets (`-p`/`--preset text|digital|ocr|best`) with a plain-language selection guide in `README.md` (64 passing black-box tests, 2 real-API tests skipped).

Unreleased local work (not tagged): HTTP timeouts on Mistral/Datalab calls, POST retry only on `429`, atomic markdown/sidecar writes, literal glob-like filenames, shared `requests.Session` across a batch. pytest excluding `real_ocr`: 66 passed, 5 skipped. Push that commit and open a PR before any `v1.6.1` / `pdftools` pin bump.

Next concrete steps when picking back up:
- Push the unpushed Phase 1+2 commit and open a PR. Do not tag until `VERSION` is patch-bumped.
- On macOS, run `pdftools update && pdftools doctor pdfocr` to pull `v1.6.0` and verify optional dependencies.
- Optionally install PyMuPDF (`~/repos/pdfocr/.venv/bin/pip install pymupdf`, AGPL-3.0) for `-p digital` / `-b digital` and add `DATALAB_API_KEY` to `.env` for `-p best` / `-b chandra`.
- Smoke-test `-p digital`, `-p ocr`, and `-p best` (plus `--crush`) on real documents and compare output quality.
- Revisit the standalone `manifest.json` VLM enricher in `BACKLOG.md` if native `--describe` annotations need richer figure descriptions or structured SVG/Mermaid reconstructions.
- Review the 2026-12-16 downstream ingestion field notes added to `BACKLOG.md` (`--triage`, clean text-only `--describe` without dangling links, `--page-markers`, `--pages`, 401/402 vs. 429/5xx exit separation, `--manifest` provenance/cache, plus small `load_dotenv`/`--layout` papercuts and explicit non-goals) when scoping `v1.7.0`.

## System note

Shebang is `#!/usr/bin/env python3` — the script re-execs itself under this
project's own `.venv/bin/python3` (see `CLAUDE.md`). Do not hardcode an
absolute interpreter path in the shebang.
