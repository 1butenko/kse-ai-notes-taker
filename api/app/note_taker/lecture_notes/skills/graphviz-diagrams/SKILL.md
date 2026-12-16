---
name: graphviz-diagrams
description: Use for a structure with branches, loops or dependencies - decision trees, algorithms with decisions, state machines, taxonomies, a concept map. Not for data, quantities or time (use ojs-interactive or svg-figures) and not for a straight chain of steps (use a numbered list). Graphviz {dot} cells are drawn at render time, so their errors come back to you; prefer them over Mermaid for important diagrams.
---

# Graphviz diagrams

Quarto docs: Diagrams (quarto.org/docs/authoring/diagrams.html). Graphviz reference:
graphviz.org/doc/info/lang.html, graphviz.org/doc/info/attrs.html.

`{dot}` cells are turned into inline SVG while `render_notes` runs. A syntax error makes the
render fail with Graphviz's message, so you can fix it.

## When not to use it

A box-and-arrow diagram helps only when the arrows carry structure the text cannot show at a
glance. Do not draw:

| Idea | Use instead |
|------|-------------|
| Data, a function, a distribution, an error or gap, a forecast, a train/test split, anything over time or with axes | An `{ojs}` plot (ojs-interactive) or an SVG figure (svg-figures) |
| A straight chain of steps (A, then B, then C) | A numbered list |
| Two or three things side by side | A table or a tabset |
| The same steps as an earlier diagram | Refer back to that figure |
| A second roadmap, workflow or concept map | Nothing: the note has at most one overview diagram |

## Template

````markdown
```{dot}
//| label: fig-concepts
//| fig-cap: "How the main ideas connect"
digraph G {
  rankdir=LR;
  bgcolor="transparent";
  node [shape=box, style="rounded,filled", fillcolor="#eef4fb", color="#4a78b5",
        fontname="Helvetica", fontsize=12];
  edge [color="#666666", fontname="Helvetica", fontsize=10];

  matrix  [label="Матриця A"];
  eigen   [label="Власні значення λ"];
  vectors [label="Власні вектори v"];

  matrix -> eigen   [label="det(A − λI) = 0"];
  eigen  -> vectors [label="(A − λI)v = 0"];
}
```
````

- Cell options allowed: `label` (must start with `fig-`), `fig-cap`, `fig-alt`, `fig-width`,
  `fig-height`, `fig-align`. Start each with `//|`.
- Quote every label that has spaces, Cyrillic or symbols.
- `rankdir=LR` suits a short process; `TB` suits hierarchies and anything longer.
- Group related nodes with `subgraph cluster_x { label="..."; style="rounded,dashed"; ... }`.
- Use at most 3 fill colours with meaning, and say in the caption what they mean.
- Keep it readable: the diagram is shrunk to the width of the text column. At most 5 nodes in
  one left-to-right row (otherwise use `TB`), at most about 10 nodes in all, and short labels
  (a few words; put details in the text). Split a bigger picture into two figures.
- Not allowed: `image=`, `imagepath=`, `shapefile=`, `fontpath=`. Diagrams cannot load files.

## Diagram ideas for lectures

| Situation | Diagram |
|-----------|---------|
| The lecture's ideas and how they depend on each other (the note's one overview diagram) | Concept map (`digraph`; `TB` above 5 nodes) |
| Classification or taxonomy | Tree (`TB`, `shape=box`) |
| An algorithm with branches | Flowchart (`shape=diamond` for decisions) |
| States and transitions (automata, Markov chains, life cycles) | `circle` nodes, labelled edges |
| Cause and effect | `LR` graph, edge labels for the mechanism |
| Proof structure: which lemma gives which result | `TB` graph from axioms to theorem |

Reference every diagram in the text ("@fig-concepts shows..."). Say what to look at; a diagram
nobody explains is decoration.
