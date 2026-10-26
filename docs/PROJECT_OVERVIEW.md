# Relict — Project Overview

A detailed account of what this project is, how it's built, and what changed
across its development, for anyone picking it up later (including future
sessions of the AI agent that built it).

## The problem this solves

Over years of work, a developer accumulates hundreds of projects, scripts,
libraries, and — in the Claude Code era — skills and agents, scattered
across a machine with no central index. The practical cost shows up every
time an AI coding agent starts a new task: with no memory of what already
exists, it will happily reimplement a tool that's sitting three directories
away. Relict exists to close that gap. It is a local, read-only index of
everything already built on this machine, queryable by an AI agent (or a
human) before new work begins, so the question "do I already have something
for this?" has a real, evidence-backed answer instead of a guess.

The name is deliberate: a relict is a surviving fragment of something built
before. That's exactly what the index holds — not a tool that watches or
modifies anything, just a map of what already exists.

## Architecture at a glance

The project has two halves that share one SQLite file as their only
interface:

- A **Python backend** (`src/relictindex/`) that walks the filesystem,
  classifies what it finds, and writes structured records and
  relationships into `data/relict.db`. Exposed as the `relict` CLI.
- A **React/TypeScript dashboard** (`dashboard/`) that reads an exported
  snapshot of that database and renders it as an interactive, force-directed
  graph in the browser.

Nothing in either half ever executes, modifies, or deletes a file it
discovers. The scanner only ever calls `os.lstat` and `open(path, "rb")` to
read — never write modes, never subprocess calls, never symlink traversal
outside the scanned tree.

## The backend, piece by piece

**Scanner.** Walks the configured roots (default: the whole home directory)
with a deliberately conservative set of rules: it never follows symlinks,
never opens image/video/audio files (metadata only — filename, size,
timestamp), never reads `.env` files, private keys, or other
credential-shaped files, and — after a safety review caught it reading too
broadly — never descends into `.claude/`'s own runtime data (session
transcripts in `projects/`, environment dumps in `session-env/`, shell
history in `shell-snapshots/`). Only the developer-authored parts of
`.claude/` (skills, agents, commands, hooks, plugins, plans, settings) are
scanned. That restriction exists because the first version of the scanner
would have read exported secrets from shell snapshots and the full content
of past conversations — a real gap, caught and closed with a regression
test before it shipped broadly.

**Classifier and analyzers.** Every file that passes the safety filters gets
classified into one of: project, tool, component, skill, agent,
configuration, documentation, or multimedia. Structured manifests
(`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, SKILL.md
frontmatter) are parsed for names, descriptions, and dependencies; READMEs
are mined for a first-paragraph description; shebangs and executable bits
mark tools.

**The index.** One SQLite file with an FTS5 full-text search table and a
relationships table encoding `contains` (a project contains a file),
`depends_on` (parsed from manifests, resolved against other indexed
projects where possible), and `shares_component_with` (identical file
content hash found in more than one project — a cheap but effective way to
surface vendored or duplicated code). Record IDs are a stable hash of the
absolute path, so re-scans are plain upserts, not inserts.

**Incremental behavior.** This was tested live, not just asserted: a real
skill was added to `~/.claude/skills/`, scanned, and immediately appeared in
search with correct metadata. It was then deleted from disk and rescanned —
the record stayed in the database (nothing is ever hard-deleted) but its
`scan_status` flipped to `missing`, and it correctly dropped out of normal
search results. The index tracks what's actually true right now, not a
snapshot frozen at first-scan time.

**The CLI.** `relict scan` (with `--dry-run` for a no-write preview),
`search`, `show`, `status`, `verify` (a read-only drift check against disk),
and `map` (exports the graph and serves the dashboard).

**Current scale.** 219,635 indexed records, 507 detected projects, 653,341
relationships, scanned from the full home directory.

## The dashboard: how it evolved

The dashboard went through several real redesigns, not just incremental
polish, each driven by direct feedback and verified with actual
screenshots and interaction tests rather than code review alone.

**First build** established the basics: a canvas-rendered force-directed
graph (d3-force physics, custom canvas drawing rather than SVG or WebGL —
deliberately chosen for the file-count scale involved, around three
thousand architecture-level nodes), search, type filters, and a node detail
panel.

**The "1000x better" pass** added a proper Overview panel — stat tiles and
bar charts for record-type distribution, top languages, biggest projects,
and relationship-type breakdown — built against a color palette pulled from
a dedicated data-visualization skill and run through an actual
colorblind-safety validator rather than chosen by eye. It also added
hover tooltips, degree-based node sizing (hub nodes are visibly larger),
and PNG export. A real physics bug was caught here: disconnected nodes
drifted without bound under the force simulation's repulsion, which blew
out the auto-fit calculation until the entire graph was a speck in a sea of
empty space. Fixed with a centering force and an outlier-trimmed bounding
box.

**The navigation redesign** replaced a cramped three-column layout with a
full-screen graph and floating drawers, plus a click-to-drill-down "local
view": selecting a node and choosing "Focus on this node" flies the camera
to just that node and its neighbors (configurable 1 or 2 hops), with a
breadcrumb trail back out. The first version of this got the core idea
wrong — it was swapping out which nodes were rendered at all, so the rest
of the graph disappeared entirely. The corrected version keeps the entire
graph loaded at all times; drilling in is purely a camera move plus
dimming everything outside the current focus to faded, unlabeled dots in
the background. This also fixed an unrelated stutter, since there's no
longer a physics simulation rebuild on every navigation — d3's built-in
zoom transition glides across the same persistent layout instead.

**A senior-level usability audit** was run deliberately against the live
app — actual keyboard-tab-order tests, actual mobile-viewport screenshots,
actual attempts to open two drawers at once — rather than inspection alone,
specifically to surface problems that only show up under real use. It
found that the graph canvas was completely unreachable by keyboard (a
`tabindex="-1"` canvas with no accessible alternative), that most clickable
elements were `<span>`/`<li>`/`<strong>` with `onClick` handlers rather than
real buttons (which breaks both keyboard operability and screen-reader
semantics), that two drawers could overlap and visually clip each other,
that the "jump to a node" control was a flat `<select>` with roughly two
thousand options (unusable on touch, no real search), and that the mobile
layout technically avoided breaking but had never had a real design pass —
a fixed-pixel padding calculation was eating nearly a third of a phone
screen's width.

Each finding was then fixed and reverified: every interactive element is
now a real `<button>`; a new accessible combobox (full ARIA
combobox/listbox pattern, arrow-key navigation, type-to-filter) replaced
the flat select and doubles as the complete keyboard/screen-reader path
into the graph, backed by a live region that announces the current
selection; opening one drawer now closes the other; the mobile layout uses
viewport-relative padding and edge-to-edge sheets with properly sized tap
targets; and the current focused view is now reflected in the URL
(`?focus=<id>&hops=N`), so a specific view is actually shareable. That last
feature exposed a genuine bug during testing — a React effect that writes
view state to the URL was firing on the very first render, before the page
had a chance to read an incoming deep link, silently wiping it. Caught by
testing the actual page-load behavior rather than trusting the code, and
fixed by capturing the initial URL state once, synchronously, before any
effect could race it.

**A skill-driven polish pass** reviewed the dashboard against a design
skill's own checklist of generic "AI-generated" visual tells and found a
genuine match — a shortcuts list formatted as a middle-dot-separated string
— which was replaced with a proper two-column list. It deliberately did
not strip every instance of a flagged pattern (uppercase field labels, for
instance) where the pattern is actually a legitimate, functional convention
in a dense data tool rather than decorative filler. Viewport culling was
also added to the canvas renderer (nodes and edges outside the visible
area are skipped during drawing, not just dimmed), measured at a sustained
60 frames per second while actively zooming the full graph.

**The rebrand** renamed the project from its working name to Relict
throughout: the CLI command, the Python package, the default database
filename, the dashboard's title and wordmark, and every documentation file.
The visual identity changed too — a shard-shaped brand mark in place of a
generic rounded gradient square, and a warm amber accent color driving all
UI chrome (buttons, focus rings, hover states). That accent color is
deliberately kept separate from the graph's own node colors, which remain
the validated, colorblind-safety-checked palette from the data-visualization
pass; branding and data encoding are different concerns; changing one
should never risk the other.

## Safety, and how it's actually verified

Every safety guarantee in this project has a corresponding automated test
that exercises it directly, not just a docstring claiming it. Media files
are proven never opened by monkeypatching `open()` to raise an exception if
called on one and running a full scan against a fixture directory
containing them. Sensitive files are proven unread by scanning a fixture
`.env` with a known fake secret and asserting that value appears nowhere in
the resulting database. Symlinks are proven unfollowed by placing one that
points outside the scanned tree and asserting the target is never visited.
The `.claude/` restriction has its own dedicated test suite. Twenty-two
tests in total, run before every change that touched the backend.

## What's deliberately not built

A filesystem watcher for live updates — today, staying current means
re-running `relict scan`. Semantic or embedding-based search — the index
uses keyword/full-text search only, consistent with an explicit decision
to get reliable local search working before adding anything that would
need to send data to an external model. An MCP server wrapping the CLI as
native Claude Code tools — documented as an option in
`docs/CLAUDE_INTEGRATION.md` but not built or registered, since that's a
capability that should be added deliberately, not by default.

## Technology choices, and why

A few decisions were made deliberately rather than by default, and are
worth recording here so a future change doesn't undo them without
realizing why they were made:

- **SQLite with FTS5, not a server-based database.** The whole index is one
  file. It needs no running service, is trivial to back up (copy the file),
  and is fast enough at this scale (hundreds of thousands of records) that
  a heavier database would add operational cost without a real benefit.
- **Canvas, not SVG or WebGL, for the graph.** SVG's DOM becomes unwieldy
  past a few thousand live elements; WebGL would add real complexity and a
  dependency on a 3D library for a fundamentally 2D visualization. Canvas
  sits in between: full custom control over drawing, and the viewport
  culling added during the polish pass keeps per-frame cost tied to what's
  actually on screen rather than total graph size.
- **No GSAP or other animation library.** Every transition in the dashboard
  — drawer entrances, the camera flying between focused nodes — is done
  with native CSS transitions or d3's own zoom interpolation. This was a
  deliberate call made after reading GSAP's own React integration guide and
  confirming it would add two new runtime dependencies for effects CSS
  already covers at no extra cost.
- **No 3D anywhere.** A network of three thousand nodes is already hard
  enough to read in two dimensions; a 3D treatment would add occlusion and
  camera-control complexity without making anything easier to understand,
  and was explicitly ruled out for that reason rather than simply not
  considered.

## Where it lives

The repository is pushed to `github.com/harry-sandhu/Relict` as a private
repo. The working directory on this machine is still named `Global` —
only the project's own identity (code, CLI, branding, documentation)
was renamed, not the folder it lives in. The integration snippet that
would tell Claude Code to consult this index automatically in other
projects lives in `docs/CLAUDE_INTEGRATION.md`, written but not yet added
to `~/.claude/CLAUDE.md` — that step is left for whenever it's wanted,
deliberately not applied automatically.
