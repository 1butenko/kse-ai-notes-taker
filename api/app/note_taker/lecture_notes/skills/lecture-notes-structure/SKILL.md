---
name: lecture-notes-structure
description: Use first, for every note. The shape of a lecture page - the opening hook, objectives, one idea per section with stable ids, recap and key terms - and the Quarto Markdown basics (headings, cross-references, footnotes) the page is built from.
---

# Lecture notes structure

Quarto docs: Markdown Basics (quarto.org/docs/authoring/markdown-basics.html), HTML Basics
(quarto.org/docs/output-formats/html-basics.html), Cross References
(quarto.org/docs/authoring/cross-references.html).

You write only the **body** of `/notes/index.qmd`. The server adds the title (the lecture topic),
the table of contents, numbering, citations and styling. Never write a `---` metadata block.

## The page shape

1. **The hook** (when the lecture needs one): the `.hook` div the `motivation` subagent drafted
   in `/notes/motivation.md`, first in the body, with no heading and no callout. See
   `motivation-hooks`.
2. **What you will learn**: a `callout-note` with the `learning-goals` class and 3 to 5 concrete
   objectives ("compute...", "explain why...", "recognise when..."). No section heading before
   it. The page draws it as a card: the first sentence under the title, then one row per goal.
   Write each goal as a short bold label, a backslash line break, and one line that says what the
   student will be able to do. Use a bulleted list; the rows are not numbered.
3. **Concept sections**: one `##` per big idea from the syllabus subtopics, in teaching order.
   Inside each, `###` for sub-steps. Each section follows: intuition, then the formal statement,
   then a worked example, then a check-yourself question. Add a visual where it shows something
   the text alone cannot; a section without one gets none.
4. **Putting it together**: how the ideas connect, in a short paragraph or table. Use a concept
   map (`{dot}`) only when the ideas connect in more than a straight line. It is the note's one
   overview diagram: no separate roadmap or workflow diagram besides it.
5. **Summary**: a `callout-important` with the 5 to 8 points a student must remember.
6. **Key terms**: a two-column table (term, meaning), with the original-language term in
   brackets when the reading is in another language.

```markdown
::: {.callout-note .learning-goals title="What you will learn"}
By the end of this note you should be able to:

- **Choose a baseline**\
  Pick the mean, naïve, seasonal naïve or drift forecast for a series and say why.
- **Check the residuals**\
  Read a residual plot, histogram and ACF, and run a portmanteau test.
- **Measure accuracy**\
  Compute MAE, RMSE and MAPE on a test set and compare methods with them.
:::
```

Keep sections short. One idea per section beats one long section with many ideas. Aim for a page
a student can read in 20 to 40 minutes.

## Headings and ids

```markdown
## Eigenvalues as stretch factors {#sec-stretch}

### Finding them {#sec-finding}
```

- Give every `##` an id starting with `sec-`, lowercase, words joined by `-`.
- Do not start the body with `#` (level 1); the title is already there.
- Refer to a section with `@sec-stretch`. Quarto writes "Section 2" (or the localised word).

## Cross-references

| What | Label | Reference |
|------|-------|-----------|
| Section | `## Title {#sec-name}` | `@sec-name` |
| Figure (diagram or SVG) | `//| label: fig-name` or `![Cap](assets/x.svg){#fig-name}` | `@fig-name` |
| Table | caption line `: Caption {#tbl-name}` under the table | `@tbl-name` |
| Equation | `$$ ... $$ {#eq-name}` | `@eq-name` |
| Definition / theorem | `::: {#def-name}` / `::: {#thm-name}` | `@def-name` |

Every label you reference must exist; `render_notes` reports unresolved ones.

## Text

- `**bold**` for the first use of a key term, `*italic*` for emphasis. Do not overuse either.
- Footnotes `^[like this]` for asides that would break the flow; they show in the margin.
- Lists for steps and enumerations, prose for explanations. A list of fragments does not explain.
- Horizontal rules: `***` (never `---`).
- Links only to `https://` pages that a reading cites; never invent URLs.
