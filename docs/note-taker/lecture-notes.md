# Lecture-notes agent (visual notes)

A deep agent that turns **one lecture's readings** into a **visual study page**. The page is a Quarto document rendered to HTML, with diagrams, interactive figures, worked examples and self-checks. It explains at least as well as the readings and cites them.

It is separate from the [orchestrator](orchestrator.md) and is the only way the app writes notes (it replaced the older multi-stage notes pipeline). It is started from the lecture page with **Write the notes**.

- Code: [`api/app/note_taker/lecture_notes/`](../../api/app/note_taker/lecture_notes/)
- Prompts: Langfuse `note-taker/lecture-notes/{writer,reviewer,motivation,skills-system,request}`, fallback `lecture_notes/prompts/*.md`
- Skills: Langfuse Skills tagged `lecture-notes`, fallback `lecture_notes/skills/<name>/SKILL.md`

## How a run goes

```
Lecture page "Create visual notes"
  -> API  POST /lecture-notes/{course}/{session}/runs     202, row in lecture_note_runs
  -> worker POST /lecture-notes/runs -> runs.execute_run  (thread)
       load_lecture: the lecture's readings as text (PDF pages, transcripts, Markdown, Word)
       lecture-notes-writer (create_deep_agent, StateBackend)
         files: /lecture/brief.md, /readings/NN-*.md, /skills/<name>/SKILL.md
         tools: write_todos, ls/read_file/write_file/edit_file/glob/grep, task, render_notes
         subagent: motivation (the hook; web_search, page_images, check_image)
         subagent: reviewer (reads only)
       last good build -> S3 courses/<course-id>/lecture-notes/<session>/<run>/
  -> API  GET /lecture-notes/runs/{run}/site/index.html   sandboxed iframe on /lectures/.../visual
```

The writer's prompt sets this workflow:
1. Plan with `write_todos`.
2. Read the brief, the skills it needs and every reading.
3. Call `task("motivation")` once; if the subagent drafted a hook, the note opens with it (see [The hook](#the-hook)).
4. Outline: sections in teaching order, a worked example for each, and a visual only where it shows what text cannot; then one to three `{ojs}` explorers for the ideas a student can vary.
5. Write `/notes/index.qmd` (body only) and any `/notes/assets/*.svg`.
6. Call `render_notes` and fix problems until it says OK.
7. Call `task("reviewer")` once and fix what it reports. A second review is allowed only after large changes.
8. Render again and finish with a short report.

## Inputs

`readings.load_lecture(uploads_dir, course, session_id)` reads only this lecture's files. It uses the reading helpers in `app.worker.sources`:
- **PDF excerpts:** each page's text, replaced by the vision transcription where there is one. Each page carries a marker with its PDF page and printed page.
- **Markdown, text and Word files:** read as one page.

The reading text is capped (`LECTURE_NOTES_MAX_CHARS`, default 400k characters). The brief lists what was cut, along with garbled or blank pages.

Each reading gets a citation key (`@r1`, `@r2`, …). The server turns these into Quarto CSL references, so the note can cite `[@r1, p. 34]`.

The agent's files under `/lecture/`, `/readings/` and `/skills/` are write-protected by `FilesystemPermission` rules. The reviewer may not write anything.

## `render_notes`

The writer's only custom tool. It takes no arguments.

1. It checks the note against an **allowlist** (`validate.py`). The note is model-written and rendered on the server, so nothing in it may execute, read files or reach outside the page:

| Area | Rule |
|------|------|
| Front matter | Not allowed; the server writes it |
| Cells | Only `{dot}`, `{mermaid}` and `{ojs}` with allowlisted options (`label: fig-…`, `fig-cap`, `echo`, `panel`, …). Other code goes in plain fences (```` ```python ````) and is only displayed |
| Markdown | No shortcodes, raw blocks or raw attributes |
| HTML | Only `kbd sub sup br details summary`, without attributes |
| Divs and spans | Allowlisted classes (callouts, `learning-goals`, `hook`, `quiz` / `question` / `explanation` / `correct`, `steps`, `try-it` / `solution`, `summary`, `panel-tabset`, columns, margin, layout) and attributes; ids prefixed `sec- fig- tbl- eq- def- thm- exm-` … |
| The hook | At most one `::: {.hook}`, before the first `##` heading |
| Quizzes | A `.quiz` holds only `.question` divs (1 to 6); each question has one list of 2 to 6 choices with exactly one `[...]{.correct}`, and may have an `.explanation`. No final period on a question or a choice, even after math, and no citations, cross-references, footnotes or links anywhere in a quiz or a try-it (`quiz_issues`) |
| Steps and try-its | A `.steps` is one numbered list of 2 or more steps. A `.try-it` has an `answer=` of 1 to 6 values separated by `;` that `answers.py` can read (numbers, `1/2`, `\frac{1}{2}`, `2\sqrt{3}`, `\pi/4`), and exactly one `.solution`; `answer=` and `.solution` only there (`block_issues`) |
| File names | No reading's file name in the text (`file_name_issues`; `tools.render` adds the lecture's own file names): readings are cited by key |
| Images | The note's own `assets/<name>.svg`, or up to 6 `https://` images from the web. A web image is hot-linked and its caption must hold a source link (`Source: [title](https://page)`). In an agent run each must have been checked with `check_image`; a teacher's edit may use any such image |
| SVG assets | Parsed element by element: no script, `foreignObject`, `image`, event handlers or external references. SMIL animation (`animate`, `animateTransform`, `animateMotion`, `set`, `mpath`) is allowed, except animating `href` or `on*`. Layout (`svg_layout.py`): a `<text>` that a line, curve, shape edge or another label runs through is refused, including where animated elements move to. Label boxes are estimated from font size and character count; labels with a halo (`stroke` + `paint-order="stroke"`) and rotated text are exempt |
| Links | `http(s)`, `mailto` and `#` only |
| OJS | At most 9 cells (three explorers of graph, toggles and live caption). The graph comes first: in a run of cells, a control (`viewof` without a Plot) may not come before the graph (`ojs_order_issues`). No `$` TeX in a cell (it is never typeset): Unicode math. No network, storage, frame access, imports or eval |
| Math | No `\href`, `\url`, `\require` or `\input` |

Problems come back with their line numbers, so the agent can fix them.

2. It adds our front matter:
   - `engine: markdown`, `execute.enabled: false`.
   - HTML options: TOC, numbered sections, MathJax, footnotes in the margin. Citations use `templates/numeric-superscript.csl`: only a small superscript number in the text (no title, no hover: `citations-hover: false`), linked to a numbered "Sources" list ("Джерела") at the end of the page. Each source links to its course file in the web app's viewer (`PUBLIC_WEB_URL/api/files?path=…`, at an excerpt's first page, opened in a new tab; `LectureBundle.bibliography`); a source the viewer cannot open, or a page rendered without `PUBLIC_WEB_URL`, is plain text. Re-renders and edits compare citations without the links. Reading titles are cleaned for it (`readings.clean_title`: no extension or underscores).
   - The CSL references.
   - Ukrainian callout and cross-reference titles when the syllabus is Ukrainian; Quarto's own file is `ua`, not `uk`.
   - The web app's look: `theme: [default, kse-theme.scss]` sets Bootstrap's colours, font and radius to the KSE tokens; `lecture-notes.css` holds the shadcn tokens (`--background`, `--muted-foreground`, ...) and draws callouts, tabsets, tables, code, `details` and Observable inputs like the app's shadcn components. Steps (`.steps`): Ant Design's small vertical Steps, a frameless numbered timeline with the formula on its own line. A try-it card (`.try-it`) is one form field: the task is its label, the answer box is a formula editor like Desmos's, a MathLive `math-field` (ES module from jsDelivr, pinned with SRI) that shows the typeset formula as it is built and is edited in place (/ makes a fraction, ^ a power, sqrt a root), so no one types LaTeX; a calculator button inside the box opens a Khan Academy-style keypad (tabs 123 / Operators / Functions; arrows, backspace and a check key); there is no helper text; Check sets the field's state (success, error, warning) and checks the value with the same grammar as `answers.py` (equivalent forms, a list in any order, a rounded decimal accepted); "Show solution" appears only after a first attempt. a right value passes the task (`kse-check`). Without MathLive it falls back to a plain text field (1/2, sqrt(2), pi) with a MathJax preview; the summary (`.callout-important .summary`) as the learning-goals card in green; two graphs to compare as one card of clickable graphs (`.graph-choice`): until a graph is clicked the rest of its section (or hook) is held back (`data-kse-gated`, set before OJS runs from the `ojs-module-contents` script), then the page shows the verdict as an outlined Ant-style Alert, green with `data-right` or red with `data-wrong` and a hint to try the other graph; the student may pick again; a right pick passes the card (`kse-check`). "Test yourself" (`## Test yourself {.unnumbered .test-yourself}`, or older notes' section of that name or first quiz section after the Summary) is drawn dark and flat (no shadow), the shadcn tokens turned for a dark surface. Quiz options keep text and inline math on one line, the script strips a final period from questions and options, and a one-question quiz has no counter or Previous. One vertical rhythm (`--block-gap`): the page's main and its sections space their blocks with a single gap (flex column, or Quarto's grid row gap on wide screens) and blocks have no vertical margins, so every block has the same space above and below. Quarto widens any div holding a citation to the whole screen (`page-full`); the CSS keeps quizzes, callouts and the hook in the text column. Plot graphs span the text column at their aspect ratio, `Inputs.radio` draws as a row of chips in the quiz choices' look (under the graph, with a `.ojs-caption` line), and the hidden code's copy button of an OJS cell is not shown. Callouts are Cards with a lucide icon for their kind; the objectives callout (`.callout-note .learning-goals`) is a Card whose goals are table rows, each a bold label over a muted line. A quiz (`::: {.quiz}`) is shadcn's Questionnaire in a Card: a script in `templates/notes-head.html` shows one question at a time with its progress, choices as light borderless rows with a radio dot (a hover tint; the chosen row a soft highlight), Check / Next and Previous, the right and wrong answers in the success and destructive tones, the `.explanation` after Check, and a score with Try again; once every question has been answered right (in any attempt) the quiz is passed (`data-kse-passed`, `kse-check`). Its labels follow the page's language. Without JavaScript the questions read in order, the right choice in bold. KSE Sans ships with the page (`templates/fonts/`, published under `fonts/`).
   - The student navbar (script in `templates/notes-head.html`), sticky under the title, in the preview toolbar's look: a section outline menu, a progress indicator (sections in reading mode, percent read otherwise) and a **Reading mode** switch. Reading mode shows one section at a time (the opening before the first `##` is one), with **Previous** / **Next** buttons at its end (the next section's name beside Next) and **Finish the lecture** on the last section. Sections open by progress: a section that ends with a check (a quiz, a try-it or a graph choice) has no Next; a status line says to answer it, and passing it (each check sends `kse-check` with `passed`) opens the next section by itself after a short pause ("Correct. Opening …"). A section without a check at its end shows Next. Sections after an unpassed check stay locked; Previous always goes back, and a passed section shows Next when revisited. Checks inside a section still hold back what follows them (graph choice); the outline, the left TOC and links to another section switch sections, an interaction inside a section never does. The setting is remembered (in memory inside the sandboxed preview). Without JavaScript there is no navbar and the whole page shows.
   - The page header and footer (styled in `templates/lecture-notes.css`): the KSE logo (`templates/kse-logo.svg`, inlined) with a "Notes" badge and the course's lecturer ("Lecturer: name", from `team.lecturer_name`, set on the bundle by the run and the re-render; left out when the course has none), and a footer with "Generated with ♥ by KSE Note Agent" and a sign-off line. The agent may write that line to `/notes/sign-off.txt`: one plain-text line of at most 120 characters, escaped, checked by `check_sign_off`. Without it a default line is shown in the page's language.

3. It renders with `quarto render index.qmd --to html --no-execute`:
   - in a fresh temporary project;
   - with a time limit and a shared concurrency gate;
   - with an environment stripped of our secrets.

4. It reports OK with a summary and Quarto's warnings (unresolved references or citations), or the failure log. The last good build is kept and published at the end. Renders are capped (`LECTURE_NOTES_MAX_RENDERS`, default 12).

**Re-rendering without the model.** After a change to our page (front matter, theme, CSS, header, footer), a finished run can be rendered again from the body and assets it published, with no model calls: `docker compose exec worker python -m app.note_taker.lecture_notes.rerender <run-id> ...`. It keeps the agent's sign-off, replaces the run's published files, and refuses when the lecture's readings changed since the run (the citation keys would point at other readings). Versions published before titles were cleaned carry the raw file names; the check accepts those too (`LectureBundle.references(clean=False)`).

How the visuals are drawn:

| Visual | Drawn | Errors |
|--------|-------|--------|
| `{dot}` (Graphviz) | At render time, inline SVG | Reported to the agent |
| `{mermaid}` | In the browser (bundled script), in the notes' theme: a script in `notes-head.html` wraps `mermaid.initialize` (base theme, KSE Sans, the ink and wash colours, rounded nodes, thin lines, roomy spacing); each diagram sits in a Card the width of the text column | Not reported to the agent; the skill and reviewer re-read them |
| `{ojs}` (Observable JS) | In the browser; Inputs, Plot and d3 load from jsDelivr | Shown in the page |
| Math | MathJax from jsDelivr | — |

## Choosing visuals

The writer prompt, the reviewer prompt and the skills share one rule: a visual earns its place. Before this rule, production notes had about 5.5 `{dot}` diagrams each, mostly roadmaps and data drawn as boxes.

| Idea | Visual |
|------|--------|
| Data, a function, an error, anything over time or with axes | `{ojs}` plot (with a slider if a parameter matters) or SVG; never boxes |
| Geometry, a labelled schematic | SVG figure |
| A comparison; several views of one idea | Table; tabset |
| Branches, loops, dependencies, a taxonomy | `{dot}` |
| A timeline or message sequence | `{mermaid}` |
| A straight chain of steps | Numbered list |

- At most one overview diagram (roadmap, workflow or concept map) per note. "Putting it together" is a paragraph or table by default.
- `{dot}` size: at most 5 nodes in one left-to-right row, about 10 in all, short labels.
- Explorers: for each big idea the writer asks what a student could change. It aims for one to three explorers and starts from a template in `ojs-interactive` (combining vectors, forecast-origin split, residuals). Topics with nothing to vary may have none.
- The reviewer flags, as `should fix`, restating diagrams, straight chains, data drawn as boxes, extra overview diagrams, wide left-to-right rows and a missing explorer.

## The hook

The note opens with a hook: a few sentences and one piece of media, right under the title and before "What you will learn". Its job is to make the student want to learn the lecture. It is not a callout and has no heading, because readers skip anything that looks like a "Motivation" box. It is written as `::: {.hook}`, which `lecture-notes.css` draws as the page's lead paragraph, with full-width media, a muted caption and a short fade-in.

**The `motivation` subagent (scout).** Code: `motivation.py`; prompt: `note-taker/lecture-notes/motivation`; skill: `motivation-hooks`. The writer calls it once, before outlining. It works in three steps:

1. It decides whether a hook is needed. Introductions to the course and organisational, exam or revision sessions get none.
2. It thinks of 2 or 3 candidates and picks exactly one kind: `tangible-problem`, `application`, `nerd-snipe` or `historical`.
3. It picks one device:
   - `web-image`: a real image from the web;
   - `animated-svg`: a SMIL or CSS animation in `/notes/assets/`;
   - `try-first`: an `{ojs}` interaction the reader does before the reveal, like calmcode's "Inverse Turing Test", or a choice between pictures (two graphs side by side: which one is right?). A hook that asks a question must be try-first: the text never answers it before the reader chooses.

It writes its decision to `/notes/motivation.json` (`needed`, `kind`, `device`, `reason`, `candidates`, `sources`) and its draft to `/notes/motivation.md`. The writer puts the draft at the top of the note and keeps its facts and links. The scout may not write `/notes/index.qmd`, the sign-off, or the protected files.

**Web tools** (`web.py`). Only the scout has them, so no web text reaches the writer's context.

| Tool | Does |
|------|------|
| `web_search(query)` | One call to OpenRouter's chat API with the `web` plugin on `LECTURE_NOTES_SEARCH_MODEL`. Returns the answer and its `url_citation` sources. It is a direct HTTP call, because LangChain's OpenRouter model drops the annotations; so its cost is not on the trace. At most `LECTURE_NOTES_MAX_SEARCHES` per run |
| `page_images(url)` | The page's title, its `og:image`/`twitter:image` and its `<img>` tags with alt text |
| `check_image(image_url, source_page, source_title)` | Fetches the image once and checks with Pillow that it is a JPEG, PNG, GIF or WebP of at least 200x120. `NOTES_VISION_MODEL` describes it in one sentence, since the agent cannot see it. The image is recorded in `RenderState.web_images`, and the tool returns the Markdown to use, with the `Source:` link. At most `LECTURE_NOTES_MAX_IMAGES` per run |

**Hot-linked images.** Images are **not copied**: the page's `<img>` points at the original URL, so a removed image shows as broken, which is accepted for now. Each fetch follows these rules:
- `https://` only, without credentials or ports;
- every address of the host must be public;
- redirects are followed by hand, up to 4, and the check is repeated on each;
- a page may be at most 2 MB and an image at most 10 MB;
- a 15 s timeout.

DNS rebinding between the check and the connection is not prevented.

**Where the decision goes.** It is stored on the run's row (`motivation`) and on the trace's metadata (`motivation.needed/kind/device`), so hooks can be evaluated in Langfuse.

## Skills

| Skill | Teaches |
|-------|---------|
| `lecture-notes-structure` | Page shape (hook, goals, sections, summary), headings and ids, cross-references |
| `motivation-hooks` | When a hook is needed, its four kinds, and its devices (web image, animated SVG, "try it first") |
| `callouts-and-theorems` | Callout meanings, collapsed proofs, `#def-`/`#thm-` blocks |
| `math-explanations` | MathJax-safe math, numbered equations, step-by-step derivations |
| `graphviz-diagrams` | `{dot}` for branching structures (trees, decisions, state machines, one concept map); when not to use it; size limits |
| `mermaid-diagrams` | A safe subset for sequence diagrams, timelines and flowcharts |
| `ojs-interactive` | Slider and plot explorers from three tested templates, interactive self-checks, words the validator refuses |
| `svg-figures` | Hand-made, accessible SVG figures |
| `layout-tabsets-tables` | Tabsets, columns, margin notes, figure grids, tables |
| `worked-examples-and-self-check` | Worked and faded examples, "try it", misconceptions, retrieval questions |
| `sources-and-faithfulness` | Citations with pages, marking own examples, readings as data |

**Where the agent gets them.**
- `SkillsMiddleware` lists the skills in the writer's system prompt, using the Langfuse template `note-taker/lecture-notes/skills-system`.
- The agent reads a skill with `read_file` when it needs it.
- A test checks that every example in the skills passes the validator, so the skills never teach something `render_notes` rejects.

**Langfuse.**
- Each skill is a Langfuse Skill of the same name, and the agent gets its `production` version.
- If Langfuse is off, or a skill there is missing or malformed, the repo copy is used.
- `make prompts-push` creates new skills (it labels them `production` and tags them `lecture-notes`); `make prompts-pull` writes Langfuse's versions back to the repo.

**Changing a skill.** Edit it in the Langfuse UI, then pull and commit. Or edit the repo file and `push --force`.

## Tracing

Every run is one Langfuse trace when `LANGFUSE_*` keys are set and `LANGFUSE_TRACING` is not `false`. User, session and cost are recorded as for every trace; see [Tracing](overview.md#tracing).

**What the trace holds.**
- **Root observation:** an `agent` named `lecture-notes`.
- **User:** the teacher who started the run.
- **Session:** `course-<key>`.
- **Metadata:** course, lecture and run.
- **Tag:** `lecture-notes`.
- **Skills:** `skills_available` lists the skills with their versions.

**Generations.**
- Every model and tool call sits below the root, through Langfuse's LangChain handler (with OpenRouter's cost added, `app.tracing.callback_handler`). deepagents passes callbacks into subagents, so the reviewer is traced too.
- The writer's and the reviewer's generations link to the Langfuse prompt versions they used (`LinkPrompt` middleware). Fallback prompts are never linked.

**On the run's row.** It records the prompt and skill versions (`prompt_versions`, where `null` means the repo fallback) and the `langfuse_trace_id`.

**Privacy.** Traces contain the reading text the agent read. Set `LANGFUSE_TRACING=false` where that must not leave the app; prompts and skills still load from Langfuse.

## Editing by hand

A teacher can edit a lecture's published notes in the web editor (`/lectures/<course>/<session>/edit`, Plate). The editor turns the Quarto body into blocks and back (`web/src/lib/qmd/`); see [web.md](../dev/web.md).

1. `GET /lecture-notes/runs/{run}/source` gives the body, the SVG asset names and the readings' citation keys (`rerender.read_published`, `front_references`).
2. `POST /lecture-notes/runs/{run}/edits` checks the body with the same validator as the agent's notes (`validate_body`) and refuses with 422 and line numbers. The validator first refuses a body over 300 KB, and any line over 5,000 characters (`MAX_LINE_CHARS`), before its line checks run; the checks themselves run in linear time (no backtracking regexes), so the cap is a second guard (CodeQL ReDoS). It also refuses (409) when the lecture's readings changed since that version, because the citations would point at other readings.
3. The API inserts a run with `kind = 'edit'`, `edited_from` and `edited_by` (`runs.start_edit`). Unlike an agent run, it is never refused because another run is going.
4. The worker's `runs.execute_edit` renders the body with `rerender.render_and_publish`, with no model call. The figures are the old version's plus the editor's new or changed ones, minus those the body no longer shows (`edit_assets`). The agent's sign-off is kept. The run ends `succeeded` with the report "Edited by hand.", or `failed` with the error.

The lecture's current notes are its newest succeeded run. Earlier runs stay in the database and S3, but the web shows no version picker.

## Storage and API

**PostgreSQL `lecture_note_runs`.** One row per run:
- the course and lecture;
- the kind: `agent` or `edit`, and for an edit the run it started from and the teacher who saved it;
- the status: `running`, `succeeded`, `failed` or `cancelled`;
- the step, todos and actions, report and error;
- the published files, the readings fingerprint, the model, prompt versions, trace id and render count.

Run `make db-init` to create it.

**S3.** Files are stored under `courses/<course-id>/lecture-notes/<session>/<run>/`: `index.html`, `index_files/`, `assets/`, `lecture-notes.css`, `index.qmd`.

| Route | Purpose |
|-------|---------|
| `POST /lecture-notes/{course}/{session}/runs` | Start a run. 404 for an unknown lecture. 409 when it has no readings or a run is going. 429 from the worker when `LECTURE_NOTES_CONCURRENCY` runs are already going |
| `GET /lecture-notes/{course}/{session}/runs` | The lecture's runs, newest first, with `readings_changed` |
| `GET /lecture-notes/runs/{run}` | One run, to poll |
| `POST /lecture-notes/runs/{run}/cancel` | Stop it, before the next model call or render |
| `GET /lecture-notes/runs/{run}/source` | The published body, asset names and readings, for the editor. 409 unless the run is published |
| `POST /lecture-notes/runs/{run}/edits` | Save an edit as a new `edit` run (202). 409 when not published or the readings changed; 422 with the checker's problems |
| `GET /lecture-notes/runs/{run}/site/{path}` | A file of the lecture's newest published run, whichever of its runs `{run}` names (so a shared link shows later edits); only paths that run published |

**How the page is served.** It is model-written, so HTML is served with `Content-Security-Policy: sandbox allow-scripts …` and an opaque origin. Its own files and `https://cdn.jsdelivr.net/npm/` are the only sources it may load scripts, styles and data from. Images may also come from any `https:` host (the hook's hot-linked images). `Referrer-Policy: no-referrer` keeps those hosts from seeing the course link. `'unsafe-eval'` is allowed because OJS compiles cells in the browser. Only Quarto's hashed libraries (`index_files/`) are cached as immutable; the page, its CSS, fonts and assets are `no-cache`, because a re-render replaces them under the same names.

## Configuration (worker)

| Setting | Default | Purpose |
|---------|---------|---------|
| `LECTURE_NOTES_MODEL` | `NOTE_TAKER_MODEL` | The writer's model |
| `LECTURE_NOTES_REVIEWER_MODEL` | the writer's | The reviewer's model |
| `LECTURE_NOTES_MAX_CHARS` | 400000 | Reading text given to the agent |
| `LECTURE_NOTES_MAX_RENDERS` | 12 | `render_notes` calls per run |
| `LECTURE_NOTES_CONCURRENCY` | 2 | Runs at once on the worker |
| `LECTURE_NOTES_WEB` | true | Give the motivation scout web access (also needs `OPENROUTER_API_KEY`) |
| `LECTURE_NOTES_SEARCH_MODEL` | `OPENROUTER_MODEL` | The model behind `web_search` |
| `LECTURE_NOTES_MAX_SEARCHES` | 6 | `web_search` calls per run (pages: twice that) |
| `LECTURE_NOTES_MAX_IMAGES` | 4 | Images `check_image` accepts per run |
| `PUBLIC_WEB_URL` | empty | The web app's address, for links from the sources list to the course files |
| `LANGFUSE_TRACING` | true | Trace runs in Langfuse |

## Limits

- **The CDN.** OJS libraries and MathJax load from jsDelivr when the page is viewed. A reader without access to it sees no math or interactive figures.
- **Mermaid** errors show only in the browser.
- **Hot-linked images** can disappear or change at their source; the page then shows a broken image.
- **Web search cost** is not on the Langfuse trace (the search is a plain HTTP call).
- **Runs are lost on a worker restart.** The row is marked failed when the worker starts again.

## Tests

- `api/tests/test_lecture_notes.py`:
  - readings and the cap;
  - the validator: every allowed feature, and rejections;
  - the skills' examples pass the validator;
  - rendering with a fake Quarto;
  - a scripted writer run (an invalid render, a fix, a review, a reviewer refused a write);
  - protected files, the render limit, cancelling;
  - `execute_run` end to end with fakes;
  - skills from Langfuse and their fallback;
  - push and pull;
  - prompt fallbacks;
  - no tracing without Langfuse.
- `api/tests/test_lecture_notes_router.py`: start, refusals, worker failure, readings changed, cancel, and serving with the sandbox CSP and file allowlist.
