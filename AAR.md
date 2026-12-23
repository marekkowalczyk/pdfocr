# After Action Review

## 2026-12-22 — Tag and publish v1.6.2

**What went well:**
- Tagged `master` at `e38bc5f` after `VERSION` was already `1.6.2`, then published the GitHub Release.

**What we'll do differently:**
- Keep the suite pin update until `pdftools` `v1.1.7` is tagged. The tool tag alone does not move `VERSIONS`.

---

## 2026-12-21 — Phase 3A patch bump to 1.6.2

**What went well:**
- Phase 3A was hooks-only and already on `master`; this sitting only bumps `VERSION` for the tag and suite pin.

**What we'll do differently:**
- Cut the tool tag and suite BOM in the same sitting after the VERSION bump merges.

---


Continuous improvement log. Each session ends with a brief review: what went well, what didn't go well, what to change. This is the POOGI (Process Of Ongoing Improvement) record for this project.

## 2026-12-19 — v1.6.1 release

**What went well:**
- Merged `origin/master` first so backlog notes were not dropped, then merged Phase 1+2, bumped `VERSION` to `1.6.1`, tagged, and pinned in `pdftools` `v1.1.5`.
- pytest excluding `real_ocr`: 66 passed, 5 skipped.

**What didn't go well:**
- The feature branch was one docs commit behind `origin/master` until the pre-PR merge.

**What we'll do differently:**
- Merge or rebase the default branch before opening a tool PR if the feature branch is behind.
- Phase 3A `hooks/pre-commit` is now unblocked.

---

## 2026-12-18 — HTTP timeouts, POST retry policy, atomic outputs, shared session

**What went well:**
- Existing tests already required POST retry on `429`, so `_SafePostRetry` blocks POST retries on 5xx while keeping rate-limit retry.
- pytest (excluding `real_ocr`) stayed green: 66 passed, 5 skipped.

**What didn't go well:**
- Image "byte streaming" does not fit: Mistral/Datalab return base64 inside JSON.
- `VERSION` is still `1.6.0`.

**What we'll do differently:**
- Do not retry OCR `POST` on 5xx; a timeout after the server accepted the job is not a safe replay.
- Patch-bump `VERSION` only with the `pdftools` BOM.

---

## 2026-12-13 — Multi-backend OCR, `--describe`, use-case presets, and v1.6.0 release

**What went well:**
- Locked the three design choices cleanly before editing (`--backend digital` with optional PyMuPDF alongside unchanged `-f`/`pdftotext`; Mistral default + Datalab/Chandra `--backend chandra` + `--model`; native `--describe` inlined in Markdown, deferring standalone `manifest.json` VLM enrichment to `BACKLOG.md`).
- Shipped PR #5 (`v1.5.0`: `--backend mistral|chandra|digital`, `--model`, `--describe`) and PR #6 (`v1.6.0`: `-p`/`--preset` `text|digital|ocr|best` + plain-language "Which preset should I use?" guide in `README.md`), expanding the black-box CLI test suite to 64 passing tests (2 real-API tests skipped).
- Caught and worked around a PyMuPDF bug where spaces in `TMPDIR` break `image_path` by falling back to `/tmp`.
- Tagged and published `v1.6.0` on GitHub and updated `marekkowalczyk/pdftools` (`v1.1.4`: `VERSIONS` pin, `pdftools doctor` checks for optional `pymupdf` + `imgcrush`, `README.md`, `docs/index.html`, `CHANGELOG.md`).

**What didn't go well:**
- Left the `pdfocr` release tag and `pdftools` BOM bump out of the initial wrap-up until the user asked whether `pdftools` had been updated.

**What we'll do differently:**
- Whenever a user-facing `pdfocr` release lands on `master`, proactively follow up in the same sitting with the git tag, GitHub Release, and `pdftools` BOM + `doctor` + docs update.

## 2026-12-13 — Images sidecar + manifest + `--crush` (v1.4.0), OCR model survey

**What went well:**
- Fixed the `--images` data-loss bug cleanly in PR #3: decoded `image_base64` (data URI or raw) into `<output-stem>.images/`, rewrote Markdown links (URL-encoding spaces/special chars), sanitized paths against traversal, disambiguated duplicate IDs, and emitted `manifest.json` with pixel + normalized `[0, 1]` bounding boxes and `page_dimensions` (`width`, `height`, `dpi`).
- Staged image writes and `manifest.json` in a sibling temp directory before writing Markdown and swapping the sidecar directory, preventing stale leftovers on re-run and preserving existing files on any decode, disk, or `imgcrush` error.
- Added opt-in `--crush` (mirroring `-f`/`pdftotext` explicitness) with fail-fast `shutil.which("imgcrush")` validation before calling Mistral OCR, passing `--no-backup --no-cache --quiet --` on image paths only.
- Reused `MISTRAL_API_BASE` from PR #2 to add 17 black-box CLI tests against a stdlib HTTP stub server (42 passed, 2 skipped total).
- Captured the late-2026 OCR alternatives survey (Datalab/Chandra 2.6, LandingAI DPT-3, Reducto r-1, Gemini, PaddleOCR-VL-1.8, MinerU 2.5-Pro, Chandra OCR 2) in `BACKLOG.md` for future `--backend` scoping.

**What didn't go well:**
- Branched from a slightly stale local `master` snapshot that predated PR #2, producing an initial merge conflict on PR #3; caught immediately on PR mergeability check and resolved cleanly by rebasing onto `origin/master` and reusing PR #2's `_api_url` / `format_request_error` helpers.
- The first run of `test_crush_missing_binary_fails_before_api_call` set `PATH` to an empty directory, which hid `python3` from `#!/usr/bin/env python3` (exit 127 instead of `EX_UNAVAILABLE`); fixed by symlinking `python3` into the isolated `PATH` directory.

**What we'll do differently:**
- Always `git fetch origin master` before cutting a feature branch in cloud environments so new commits on `master` are incorporated from the start.
- When testing missing external binaries via an isolated `PATH`, keep `python3` available in that `PATH` so the shebang re-exec still runs.

## 2026-07-24 — Fast path (`-f`/`--fast`), v1.3.0

**What went well:**
- The `-f` text-layer path dropped in with minimal surface area: it reused the existing `resolve_input`/output-naming/`OcrError` plumbing and only needed a new `extract_text_layer()` plus two branches in `main()` (skip the API-key check, swap the extraction fn).
- Pushed back on the user's original "auto-detect good text vs. garbage" framing before writing any code — the honest answer was that a reliable quality gate is the hard part and a silent quality regression is worse than the status quo. The user reframed it as an explicit, opt-in, user-owns-the-judgment flag, which is a much cleaner design.
- Named the output plain `input.txt` rather than `input-ocr.txt`: the `-ocr` marker would be a lie (no OCR happens) and plain `.txt` matches native `pdftotext` output — least surprise for the muscle memory the flag is meant to serve.
- Kept poppler an *optional* runtime dep (not in `requirements.txt`), with a clear "install poppler" error when the binary is missing, so the pure-Python default install is unchanged.
- Forced `-enc UTF-8` on the `pdftotext` call for deterministic output encoding, and made `--fast --images` a hard usage error rather than a silent no-op.

**What didn't go well:**
- No automated tests for the new path (a deliberate, user-approved call). Verified manually via a hand-crafted text-layer PDF; my first throwaway test PDF had a sloppy content stream that produced garbled reading order and briefly looked like a tool bug before I recognized it as the fixture's fault.

**What we'll do differently:**
- When smoke-testing an extraction feature, build the minimal fixture correctly the first time (or use a known-good PDF) so fixture artifacts don't masquerade as regressions.
- Revisit test coverage for `-f` if it ever gains a quality heuristic or an automatic fallback to OCR — at that point the behavior stops being a pure pass-through and the judgment is no longer entirely the user's.

## 2026-07-21 — Unix citizenship, project-local venv, tests

**What went well:**
- Sysexits-style exit codes, 128+signum signal exits, and stdin/batch input landed cleanly with no regressions to the existing OCR flow — verified against a real API call before and after.
- Spotting `urltomd`'s project-local `.venv` + self-re-exec shebang pattern and porting it over fixed a real portability problem (the previous shebang hardcoded this machine's username).
- Writing the test suite surfaced a genuine bug in the test's own isolation logic: `load_dotenv()`'s bare call searches upward from the *script's file location*, not cwd or `$HOME` — env-var/HOME tricks didn't stop it from finding the real `~/.env`. Had to move the real file aside for the duration of that one test.
- Comparing `CLAUDE.md` against `urltomd`'s leaner version caught real duplication (usage/install/architecture repeated near-verbatim from README) before it caused another staleness incident like the shebang one below.
- Before making the repo public, scanning full git history for committed secrets (`.env`, API keys, tokens) first caught the gap cheaply — the LICENSE/README mismatch was found the same way, before anyone browsing the newly-public repo would.
- Tagged and published a proper GitHub release (v1.2.0) with real release notes, and verified it through the authenticated `gh api` rather than trusting an unauthenticated `WebFetch` 404 (which was just the repo being private at the time, not a broken release).

**What didn't go well:**
- `.claude/settings.local.json` was tracked in git (unlike the other two project repos), so a session's worth of one-off permission approvals showed up as unwanted diff noise and had to be untracked after the fact.
- `README.md` had claimed MIT since early in the project's history with no actual `LICENSE` file backing it — a latent gap that only mattered once the repo went public.

**What we'll do differently:**
- When comparing conventions across sibling repos (venv layout, CLAUDE.md structure, `.gitignore` contents), check whether *this* repo already diverges from the others as a first step — the divergence itself is often the thing worth fixing, not just the immediate ask.
- Before flipping a repo's visibility to public, run the secret-scan + license-file check proactively rather than waiting to be asked — both are cheap, and the cost of skipping them only shows up after the repo is already exposed.

## 2026-06-24 — Implemented all backlog milestones

**What went well:**
- All four milestones implemented in one session without needing to revisit scope
- Moving API key check into `main()` was the right fix for `--version` working without a key set

**What didn't go well:**
- Changing the shebang from `python3.11` to `python3` broke the installed command — `python3` on this system is 3.13 and doesn't have `requests`. Had to revert immediately after the user reported the error.

**What we'll do differently:**
- Before changing the shebang, verify that `python3 -c "import requests"` succeeds first
- The shebang stays `python3.11` on this machine — deps are installed there, not under the system `python3`

## 2026-05-16 — Backlog restructured into milestones; added README

**What went well:**
- Quick alignment on Unix philosophy issues — user flagged verbosity, we agreed on the fix shape and logged it
- Efficient "log it, don't code it" approach — kept the session short and focused on planning over premature implementation

**What didn't go well:**
- Ran close checklist once, then user added more work — had to re-run. Minor friction.

**What we'll do differently:**
- When user says "one more thing" after close, handle it and then re-run close as a single pass rather than partial re-checks
