# gaspol-catalog

B2B sales catalog and offer-deck engine for Claude Code. The buyer is the owner or
management of an operating company, not an investor.

Pipeline: **interview → storyline → deck → gate → visual.**

Six skills, and it is a **loop, not a line** — what the last deal learned shortens the
next one:

- **`catalog-brainstorm`** — runs first, always. Looks for your own knowledge base
  (Obsidian vault, notes folder, wiki) **before** asking anything, fills what it finds
  with provenance attached, then interviews only the gaps — and offers to write the
  answers back, so the next deal asks fewer questions than this one. No knowledge base
  on the machine? It asks everything, exactly as a first-time run should. Pressure-tests
  the pain, resolves the three things the plugin must never invent, and fixes the
  storyline spine. `catalog-master` and `catalog-variant` refuse to draft without it.

  The plugin ships the instruction to look, never an address: no path, vault name, or
  company name is committed, and `tests/guard-generic.sh` fails the build if one is.
- **`catalog-master`** — run once per product. Capability catalog, à-la-carte module
  menu, five-part enablement kit, one-pager, contact scripts, ROI calculator spec.
- **`catalog-variant`** — run per prospect. Qualifies the deal first, mines findings
  from the prospect's own documents, then builds the deck.
- **`catalog-gate`** — two blocking layers. Layer one reviews the text through the
  adversarial engine `gaspol-pitch` already ships, pointed at a buyer rubric instead
  of an investor one. Layer two reviews the rendered images against the deck text,
  because a deck can pass on text and fail on render the same day.
- **`catalog-visual`** — runs only after layer one passes. One 16:9 prompt per slide
  with the render guards baked in, logo and chapter rail left as paste-after-render
  slots, then hands the PNGs back for layer two. Image MCP optional — the prompts are
  the deliverable.
- **`catalog-finish`** — gates on both layers, bundles the deliverable, then writes
  back into the same knowledge base the brainstorm read from: the corrections that
  surfaced, what the gate caught, and the objection the buyer actually voiced in their
  own words. The deal outcome is left as an open question, never invented at ship time.

Requires `gaspol-pitch` for the review engine, plus 19 sales and strategy skills.
Run `bash tests/deps-present.sh` to check.

Version 0.13.3.

See `CLAUDE.md` for the rules and `references/b2b/` for the brain.

## Install

```bash
claude plugin marketplace add alisadikinma/gaspol-one
claude plugin install gaspol-catalog@gaspol-one
claude plugin install gaspol-pitch@gaspol-one   # required: the review engine
```

The [gaspol-one](https://github.com/alisadikinma/gaspol-one) marketplace also carries
`gaspol-dev` (execution fidelity).

## Changelog

- 0.13.3 — `corner` keeps the logo on the page and takes a single page file; `repage` checks plan `headings`; the CLI reports file errors as FAIL instead of a traceback
- 0.13.2 — `gen` oversized-ref copies are safe across parallel slides and unique per source; refs keep phone EXIF rotation and turn transparency white (also `refstrip`)
- 0.13.1 — `html-build`: a local embed's folder copy skips OUT_DIR, so OUT_DIR may sit inside it without the copy recursing
- 0.13.0 — `deckkit pptx-build` / `html-build`: one slide spec to an interactive pptx or browser deck (hidden slides, jump buttons, video timing, embed); `corner` logo, `refstrip` reference strip
- 0.12.0 — `deckkit jobdeck`: fill the `data-job` slots of an HTML deck (cover/CTA text, `*x*` emphasis, escaped) and render every slide to one PDF with headless Chrome
- 0.11.2 — rail 14: no sentence in a deck talks down the seller's ability; catalog-gate blocks it as a fourth anti-pattern
- 0.11.1 — `deckkit jdpage` renders a one-page A4 PDF from a job-description page JSON (used by gaspol-upwork)
- 0.11.0 — `deckkit vidkit` runs gaspol-video's photo tools (paste, erase, retint, inpaint) without a copy
- 0.10.0 — deckkit compose, letterhead, lockup, repage, sign; opt-in text budget (`strict_budget`); PDF refuses a page of another aspect instead of stretching it
- 0.9.1 — refgate blocks renders of real places without a photo
- 0.9.0 — deckkit covers prompts and render, isometrik-terang preset, house standard

MIT.
