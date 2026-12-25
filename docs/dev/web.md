# Web app (Next.js)

The web app (`web/`) is a Next.js App Router app with TypeScript, Tailwind and shadcn/ui (`base-nova` style on Base UI). Teachers sign in with Google (Auth.js, KSE accounts only), manage courses and lectures, and read or edit the lecture notes. It runs as the `web` service in Docker Compose (port 3000). Read `web/AGENTS.md` and the Next.js guide in `web/node_modules/next/dist/docs/` before writing Next.js code.

## Layout

| Path | What it holds |
|---|---|
| [src/auth.ts](../../web/src/auth.ts), [src/proxy.ts](../../web/src/proxy.ts) | Auth.js setup (`AUTH_ALLOWED_DOMAINS`); sends signed-out visitors to `/sign-in` (skips `/api` and the MCP paths) |
| [next.config.ts](../../web/next.config.ts) | `standalone` output; rewrites the KSE Courses MCP paths (`/mcp`, OAuth) to `MCP_ORIGIN` (default on Vercel production: the MCP's CloudFront URL). See [mcp.md](mcp.md) |
| [src/lib/dal.ts](../../web/src/lib/dal.ts), [api-token.ts](../../web/src/lib/api-token.ts) | `verifySession`, and the signed API call from the server |
| [src/app/api/[...path]/route.ts](../../web/src/app/api/%5B...path%5D/route.ts) | Browser door to the API: forwards `/api/*` with a short-lived token, streaming |
| [src/lib/api.ts](../../web/src/lib/api.ts) | Typed API client, path helpers, `ApiError` (with `detail`) |
| [src/app/(dashboard)/](../../web/src/app/(dashboard)/) | Signed-in shell (`layout.tsx`: app bar) |
| `(dashboard)/(page)/` | Pages in the centred column: `/`, `/courses/[course]`, `/lectures/[course]/[session]`, `/account`, `/hub/callback` (KSE Hub returns here after the teacher connects), `/notebooklm/callback` (Google returns here after the NotebookLM connect) |
| `(dashboard)/lectures/[course]/[session]/visual/[[...run]]` | Full-width notes viewer |
| `(dashboard)/lectures/[course]/[session]/edit` | Full-width notes editor |
| `(dashboard)/dev/notes` | Development only: viewer with fake data (`public/dev/sample-notes.html`) |
| [src/components/ui/](../../web/src/components/ui/) | shadcn components; add more with `npx shadcn@latest add <name>` |
| `src/components/course`, `dashboard`, `account` | Course, lecture and account screens |
| [src/components/course/team-panel.tsx](../../web/src/components/course/team-panel.tsx) | The course page's Team tab: `useTeam`, `TeamPanel` (members, add/remove TA, hand over), activity (`describeEvent`), `RoleBadge` |
| [src/components/course/student-ai-panel.tsx](../../web/src/components/course/student-ai-panel.tsx) | `StudentAIPanel`: the "Claude for students" block (on/off, pause, connector URL, hide lectures or files, 7-day usage) via `getStudentAI` / `saveStudentAI`; see [mcp.md](mcp.md) |
| [src/components/lecture-notes/](../../web/src/components/lecture-notes/) | Notes viewer, polling hooks, and the editor |
| [src/components/agent/agent-trace.tsx](../../web/src/components/agent/agent-trace.tsx) | `AgentTrace`: a run's todos as steps with their actions grouped under them; used by the course agent console and the lecture notes progress section. Built on `ui/trace.tsx` and `ui/collapsible.tsx` |
| [src/lib/qmd/](../../web/src/lib/qmd/) | Quarto body ⇄ editor nodes (`convert.ts`), ids, citations, attrs; vitest tests and `fixtures/*.qmd` |

## How it works

- **Course page.** `course-page.tsx` has Course and Team views with no visible tab list: the "..." menu's Team item switches to the team and back (the Course view stays mounted). The menu holds Developer mode, Team and Start over; the syllabus is no longer re-read or replaced from it. `useTeam` loads `getTeam`; `my_role` hides Start over from TAs (the title shows no role badge). Only the lecturer and admins see add, remove and hand-over (with a confirmation). The course list shows `RoleBadge` from `CourseListItem.role`. The API's 409 naming the lecturer shows in the create-course form.
- **Viewer.** `/visual` shows the lecture's newest published notes in a sandboxed iframe (`visual-notes-viewer.tsx`); there is no version picker. `visualNotesPath(course, session, saving)` takes the run of a save being rendered and shows its progress until it is published. `siteUrl` adds `?v=2` to `index.html` so browsers drop the old immutable copy.
- **Progress trace.** `AgentTrace` takes a `TracedRun` (`status`, `step`, `todos`, `actions`, `started_at`, `finished_at`). Each `AgentAction.todo` names the todo in progress when it started; the trace shows the action under that step. A step opens while it runs or after it fails; with `collapsed` (the lecture notes progress section) every step stays closed until the reader opens it. Actions without a `todo` (before the plan, or runs saved before this field) show outside any step.
- **Editor.** `/edit` loads `NotesEditorLoader`, which opens the newest published version with `getLectureNotesSource`. The body is parsed to Plate nodes by `parseQmd` and written back by `serializeQmd`. Anything the parser can't place is kept verbatim in a `qraw` node, so a save never drops text.
- **Save.** `saveLectureNotesEdit` posts `{body, assets}`. A 422 `ApiError` carries `NoteIssue[]` (`line`, `message`). On 202 the page goes to the viewer, which polls the new run. An unsaved edit is kept in `localStorage` (`editor/draft.ts`).
- **Scheduled notes.** `course/schedule-panel.tsx` is a small block in the course page's right column, under the materials panel: a `Switch`, a one-line summary (mode, next generation, Hub not connected) and **Open schedule**. Everything else is in a `Dialog` (`sm:max-w-3xl`, scrolls inside on short screens), which opens when the schedule is turned on. Its header repeats the summary. Warnings (Hub error, lectures with no date) span the top. Below them, two columns (stacked under `md`): on the left a `Card` with a read-only `Calendar` marking Hub lecture days and planned generation days, a legend, and in its footer when lectures were last read and Refresh. On the right a `ToggleGroup` of **After each lecture** / **Weekly** / **Daily** with a hint, then a weekday `Select` and time (weekly) or a time (daily), the "Course in KSE Hub" `Select`, **Continue with Google** (the KSE Hub sign-in) until Hub is connected, and after a `Separator` the upcoming generations as `Item`s with status badges. The footer holds the notify `Checkbox` and **Done**. Each change saves with `saveSchedule`. Connecting KSE Hub stores the course path in `sessionStorage` (`hub-return`) and `hub-callback.tsx` returns there.
- **Loading and errors.** `course-loading.tsx` shows the right column as separate blocks (materials, schedule) and the notes placeholder reaches the bottom of the window; the syllabus and materials sections start closed. `app/error.tsx` and `app/global-error.tsx` are the app's error pages (with `dashboard/error-state.tsx`). The `/api/*` door answers 502 "Can't reach the server. It may be restarting…" when the API is down.
- **NotebookLM.** `course/notebooklm-button.tsx` opens the course page's right column (before the materials; `course-loading.tsx` reserves its place). It reads `getNotebookStatus`. With the import off (`enabled: false`) it only links to `notebooklm.google.com`. With it on, a click calls `authorizeNotebook` and goes to Google, keeping the course in `sessionStorage` (`notebooklm-import`); `course/notebook-callback.tsx` (page `/notebooklm/callback`) posts `{code, state, course}` and returns to the course, where the import starts. Once a notebook exists the button opens it (`notebooklm.google.com/notebook/<id>`) and a second button imports again (`startNotebookImport`, polled with `getNotebookImport` every 2 s). The logo is `public/notebooklm-logo.png`, used as a CSS mask.
- **Notifications.** `dashboard/notifications-bell.tsx` in the app bar polls `getNotifications` every minute and on `refreshNotifications()` (a window event the NotebookLM button fires so its steps toast at once), toasts new ones (on first load only those under 20 s old), shows the `notebook_*` kinds with their own icons, and marks them read when the popover closes.
- **Editor files** (`components/lecture-notes/editor/`):

| File | Holds |
|---|---|
| `notes-editor.tsx` | The editor, toolbar, save |
| `plugins.tsx`, `blocks.ts` | Plate plugins and the block types |
| `quarto-nodes.tsx`, `markdown-nodes.tsx`, `equation-nodes.tsx` | Callouts, theorems, tabs, quizzes (every question shown, labelled), figures, diagrams and equations edited in place; the insert menu's Quiz writes a `.quiz` with one question |
| `insert-menu.tsx` | `/` menu |
| `inline-pickers.tsx`, `references.ts` | `@` menu: cite a reading or refer to a numbered block; a citation reads as its sources' superscript numbers, as on the page (`citationNumbers`: first-cited order), the readings in its tooltip and editor |
| `selection-toolbar.tsx` | Toolbar over selected text |
| `block-draggable.tsx`, `block-list.tsx` | Drag handles and lists |
| `diagram-preview.tsx` | Graphviz/Mermaid previews |
| `notes-editor.css` | Draws the editor like the published page; mirrors `lecture-notes.css` and the Quarto theme |

## Interfaces

- Scripts: `npm run dev | build | lint | test` (vitest, `src/**/*.test.ts`), `npm run test:e2e:notes` (`e2e/notes/stack.mjs`).
- Local dev runs on the host: `npm run dev:local` ([scripts/dev.mjs](../../web/scripts/dev.mjs)) starts `next dev` (Turbopack) with the sign-in variables from the root `.env`, `API_URL=http://localhost:${API_PORT}` and `AUTH_URL=http://localhost:3000`. The optional Docker web (`docker compose --profile web up`) runs with `--webpack` and `WATCHPACK_POLLING=true` so edits on a Windows host are seen, and is much slower.
- `MarkdownPreview` (react-markdown, KaTeX) is loaded with `next/dynamic` in `file-viewer.tsx`, only when a Markdown reading is opened.
- Editor libraries: Plate (`@platejs/*`), `@viz-js/viz`, KaTeX.

## Conventions and gotchas

- Build UI from shadcn components; style with theme tokens (see `CLAUDE.md`).
- The published page's look lives in `api/app/note_taker/lecture_notes/templates/lecture-notes.css`. When it changes, update `notes-editor.css` to match.
- After adding npm packages, restart `npm run dev:local`; for the Docker web, rebuild it: `docker compose --profile web up -d --build -V web`.
- The `(page)` route group exists so the notes viewer and editor can fill the whole width; put a normal page under `(page)`.
