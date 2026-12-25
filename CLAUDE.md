# KSE AI Notes Taker

Monorepo: `api/` (FastAPI, Python 3.12, uv; `api/app/worker` is the model-calling worker) and `web/` (Next.js App Router, TypeScript, Tailwind, shadcn/ui). Run the api and worker with `make up` (Docker Compose) and the web on the host with `make web` (Turbopack). Read `README.md` first and `docs/note-taker/` for the AI Note Taker.

## UI: shadcn components only

- Build every UI element from shadcn components (`web/src/components/ui/`) whenever one exists. Never hand-roll a button, input, dialog, select, tabs, tooltip, card, badge, alert, etc. out of raw HTML/Tailwind.
- Missing a component? Add it with `npx shadcn@latest add <name>` (run in `web/`) and then use it. Do not copy shadcn code by hand or write a look-alike.
- Style with the shadcn variants and theme tokens (`bg-background`, `text-muted-foreground`, ...), not hard-coded colors. Use `lucide-react` for icons.
- Use the `shadcn` skill (`.claude/skills/shadcn`) before adding or changing UI. This project uses the `base-nova` style on Base UI (`@base-ui/react`), not Radix; see `web/components.json`.
- Plain HTML is fine only for layout and text (`div`, `main`, `p`, headings) or when no shadcn component fits.

## Next.js

`web/AGENTS.md` applies: this Next.js has breaking changes, so read the guide in `web/node_modules/next/dist/docs/` before writing Next.js code.

## Development docs

Before changing code, read `docs/dev/README.md` (area docs and recent changes), then the area doc for what you touch and the recent entries in `docs/dev/changes/`. Trust them before reading the whole codebase.

The Docs GitHub workflow keeps them current: on every pull request Claude updates the docs the change affects (`docs/dev/`, `docs/note-taker/`, `README.md`, the `CLAUDE.md` files and the `kse-notes-taker` skill), writes the change entry, and commits to the PR branch. You may update docs yourself in the same PR; the workflow builds on your edits. Instructions: `.github/prompts/docs.md`.

## Working here

- Use the project skill `kse-notes-taker` (`.claude/skills/kse-notes-taker`) for commands, layout and conventions.
- Web package manager is npm (`package-lock.json`); after adding packages restart `make web` (the optional Docker web needs `docker compose --profile web up -d --build -V web`).
- Never commit `.env`.
