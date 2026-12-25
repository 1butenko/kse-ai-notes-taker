---
name: ojs-interactive
description: Use when a concept changes with a parameter (a slider shows the effect), when a function, distribution or process is easier to explore than to read about, for any idea about data (a series, a gap or error, a split, a forecast; a plain plot without a slider is fine), or for a small interactive self-check. Observable JS {ojs} cells with Inputs and Plot, running in the reader's browser with inline data only.
---

# Interactive explorers with Observable JS

Quarto docs: Observable JS (quarto.org/docs/interactive/ojs/), OJS Libraries
(quarto.org/docs/interactive/ojs/libraries.html), Code Cells
(quarto.org/docs/interactive/ojs/ojs-cells.html), Layout
(quarto.org/docs/interactive/layout.html).

`{ojs}` cells run in the student's browser. They are reactive: when an input changes, every cell
that uses it re-runs. `Inputs`, `Plot`, `d3` and `html` are available without importing. A cell
may use a variable defined in a later cell, so the graph can come first.

## How an explorer sits on the page

- **The graph comes first**: right after the section heading (or where the explorer starts),
  before the explanation and before its controls. The prose about it follows.
- **The graph spans the text column.** Do not set `width` (the page scales the graph to the
  column and keeps its aspect ratio); set only `height` (about 360 to 440) if the default is
  too flat.
- **Toggles go directly under the graph**: an `Inputs.radio` of 2 to 4 short options in their
  own cell. The page draws them as a row of chips, the active one filled. Name each option by
  what it shows ("Line: slope m", "Quadratic"). When toggles drive a graph, they are its only
  controls: no slider next to them.
- **A one-line live caption under the toggles** says what the active toggle shows, in a cell of
  its own: `html\`<p class="ojs-caption">${caption}</p>\``.
- **Several parameters** (a, b, c) are one `Inputs.form` cell under the graph, never cells
  above it: the page lines their labels, number boxes and sliders up on one grid, every slider
  the same width. Give each a short label ("a, coefficient of x²").
- **No TeX in a graph.** `$...$` is never typeset in OJS output (Plot labels, ticks, captions,
  `html`/`md` text): write math in Unicode, `x²`, `−1`, `≠`, `≤`, `√2`, `π`, `y = −1`.
  `render_notes` refuses a `$` that is not a `${...}` placeholder.
- **Axes are never clipped**: set `marginLeft` (about 44) and `marginBottom` (about 40), and
  put the x label under the ticks with `labelOffset` (about 32): `x: {label: "input x →",
  labelOffset: 32}`.
- **Alt text** goes in the plot itself: `ariaLabel` (what the graph is) and `ariaDescription`
  (what it shows now). `fig-alt` does not reach an OJS graph.
- Each toggle changes what is drawn: it shows only the curves or the parameter it names, so the
  student sees one idea at a time.

## Template: one graph, toggled views (the default explorer)

````markdown
```{ojs}
//| echo: false
//| label: fig-families
//| fig-cap: "Lines and a parabola; the toggles below choose what changes (illustrative curves)"
{
  const xs = d3.range(-4, 4.01, 0.1);
  const views = {
    slope: {values: [-1, 0.5, 1, 2], f: (v, x) => v * x + 1, name: v => `m = ${v}`},
    intercept: {values: [-2, 0, 1, 3], f: (v, x) => x + v, name: v => `b = ${v}`},
    quadratic: {values: [-1, 0.5, 1, 2], f: (v, x) => v * x * x, name: v => `a = ${v}`}
  };
  const view = views[mode];
  const curves = view.values.flatMap(v => xs.map(x => ({x, y: view.f(v, x), curve: view.name(v)})));
  return Plot.plot({
    height: 420,
    ariaLabel: "Graph of a family of lines or parabolas",
    ariaDescription: caption,
    x: {domain: [-4, 4], label: "x"}, y: {domain: [-4, 4], label: "y"},
    color: {legend: true},
    marks: [
      Plot.ruleX([0], {strokeOpacity: 0.3}), Plot.ruleY([0], {strokeOpacity: 0.3}),
      Plot.line(curves, {x: "x", y: "y", z: "curve", stroke: "curve", strokeWidth: 2, clip: true})
    ]
  });
}
```

```{ojs}
//| echo: false
viewof mode = Inputs.radio(
  new Map([["Line: slope m", "slope"], ["Line: intercept b", "intercept"], ["Quadratic", "quadratic"]]),
  {value: "slope", label: "Show"}
)
```

```{ojs}
//| echo: false
caption = ({
  slope: "Slope m: four lines through (0, 1); a bigger m makes the line steeper.",
  intercept: "Intercept b: four parallel lines; b moves the line up or down.",
  quadratic: "Quadratic: y = ax²; a bigger |a| narrows the parabola, a negative a flips it."
})[mode]
html`<p class="ojs-caption">${caption}</p>`
```
````

Then the prose: what to try ("switch to Intercept b") and what to notice.

## Template: two graphs to compare (the student clicks one)

For "which picture is right?" or "A or B?": both graphs sit in one card, each whole graph is the
button (not a small A/B toggle), and the page does the rest:

- **Until the student clicks a graph, the card is all the section shows from there on.** Every
  later block of the section (tabs, toggles, hints, explanations, the rest of the text) appears
  only after the click. So put the question in the text *above* the card, and write nothing
  between the card and the rest of the section that the student needs before choosing.
- **The verdict is the page's**: a green outlined alert ("Correct" and why) for the right graph,
  a red one ("Not quite", why, and a hint to try the other graph) for a wrong one. You give the
  card `data-answer` (the right graph's key), `data-right` (why it is right) and `data-wrong`
  (why the other is wrong): one or two plain sentences each, Unicode math, no `$`. Each button
  carries its `data-key`. Do not write a separate verdict or caption cell.
- The student may switch graphs; the alert follows.

Keep the small A and B captions. Give each plot `width: 340` so its text stays readable side by
side.

````markdown
```{ojs}
//| echo: false
viewof pick = {
  const t = d3.range(-2, 2.001, 0.05);
  const graphs = [
    {key: "A", points: t.map(x => ({x, y: x * x})), alt: "Graph A: the parabola y = x²"},
    {key: "B", points: t.map(y => ({x: y * y, y})), alt: "Graph B: the sideways parabola x = y²"}
  ];
  const card = html`<div class="graph-choice" role="radiogroup" aria-label="Which graph is y = f(x)?"
    data-answer="A"
    data-right="Graph A gives one output for every input: at x = 1 it gives only y = 1."
    data-wrong="Graph B gives two outputs for one input: at x = 1 it gives y = 1 and y = −1, so y is not a function of x."></div>`;
  card.value = null;
  const buttons = graphs.map(g => {
    const plot = Plot.plot({
      width: 340, height: 220, marginLeft: 36, marginBottom: 36, ariaLabel: g.alt,
      x: {domain: [-3, 4], label: "input x →", labelOffset: 30}, y: {domain: [-3, 4], label: "y"},
      marks: [
        Plot.ruleX([0], {strokeOpacity: 0.3}), Plot.ruleY([0], {strokeOpacity: 0.3}),
        Plot.line(g.points, {x: "x", y: "y", stroke: "steelblue", strokeWidth: 2})
      ]
    });
    const button = html`<button type="button" class="graph-choice-option" role="radio" aria-checked="false" aria-label=${g.alt} data-key=${g.key}>${plot}<span class="graph-choice-caption">${g.key}</span></button>`;
    button.onclick = () => {
      card.value = g.key;
      for (const b of buttons) b.setAttribute("aria-checked", String(b === button));
      card.dispatchEvent(new Event("input", {bubbles: true}));
    };
    return button;
  });
  card.append(...buttons);
  return card;
}
```
````

## Template: a slider that changes a plot

Use a slider when the idea is a continuous change. The graph still comes first: put the slider
cell after the graph cell.

````markdown
```{ojs}
//| echo: false
//| label: fig-stretch
//| fig-cap: "The vector v and Av = λv for the chosen λ"
Plot.plot({
  aspectRatio: 1,
  x: {domain: [-3, 3]}, y: {domain: [-3, 3]},
  marks: [
    Plot.ruleX([0]), Plot.ruleY([0]),
    Plot.arrow([{x1: 0, y1: 0, x2: 1, y2: 0.5}], {x1: "x1", y1: "y1", x2: "x2", y2: "y2", stroke: "gray"}),
    Plot.arrow([{x1: 0, y1: 0, x2: k, y2: 0.5 * k}], {x1: "x1", y1: "y1", x2: "x2", y2: "y2", stroke: "steelblue", strokeWidth: 2})
  ]
})
```

```{ojs}
//| echo: false
viewof k = Inputs.range([0.2, 3], {value: 1, step: 0.1, label: "Stretch factor λ"})
```
````

## More templates

Each explorer is the graph cell, then its controls (and, with toggles, the caption cell).
Several inputs fit in one cell with `Inputs.form`. A cell in braces computes with `const` and ends with `return`. Data you make up
to illustrate an idea is your own example: say so in the caption ("illustrative data").

**Combining vectors** (span, linear combinations, bases, coordinates):

````markdown
```{ojs}
//| echo: false
//| label: fig-combination
//| fig-cap: "The combination a·v₁ + b·v₂ for the chosen a and b"
{
  const v1 = [2, 1], v2 = [-1, 1];
  const w = [c.a * v1[0] + c.b * v2[0], c.a * v1[1] + c.b * v2[1]];
  const arrows = [
    {x1: 0, y1: 0, x2: v1[0], y2: v1[1], name: "v₁"},
    {x1: 0, y1: 0, x2: v2[0], y2: v2[1], name: "v₂"},
    {x1: 0, y1: 0, x2: w[0], y2: w[1], name: "a·v₁ + b·v₂"}
  ];
  return Plot.plot({
    height: 420,
    x: {domain: [-6, 6]}, y: {domain: [-6, 6]},
    color: {legend: true},
    marks: [
      Plot.ruleX([0]), Plot.ruleY([0]),
      Plot.arrow(arrows, {x1: "x1", y1: "y1", x2: "x2", y2: "y2", stroke: "name", strokeWidth: 2})
    ]
  });
}
```

```{ojs}
//| echo: false
viewof c = Inputs.form({
  a: Inputs.range([-2, 2], {value: 1, step: 0.1, label: "a"}),
  b: Inputs.range([-2, 2], {value: 1, step: 0.1, label: "b"})
})
```
````

**A series split at a forecast origin** (train/test split, forecasts, prediction intervals):

````markdown
```{ojs}
//| echo: false
//| label: fig-split
//| fig-cap: "Training data (blue) before the origin, test data (dashed) after it, and a naive forecast whose interval widens with the horizon (illustrative data)"
{
  const series = d3.range(48).map(t => ({t, y: 10 + 0.2 * t + 3 * Math.sin(2 * Math.PI * t / 12)}));
  const last = series[origin - 1].y;
  const forecast = d3.range(origin, 48).map(t => {
    const h = Math.sqrt(t - origin + 1);
    return {t, y: last, lo: last - 1.5 * h, hi: last + 1.5 * h};
  });
  return Plot.plot({
    x: {label: "Month"}, y: {label: "Value"},
    marks: [
      Plot.areaY(forecast, {x: "t", y1: "lo", y2: "hi", fill: "orange", fillOpacity: 0.2}),
      Plot.line(series.filter(d => d.t < origin), {x: "t", y: "y", stroke: "steelblue"}),
      Plot.line(series.filter(d => d.t >= origin - 1), {x: "t", y: "y", stroke: "gray", strokeDasharray: "4 3"}),
      Plot.line(forecast, {x: "t", y: "y", stroke: "orange", strokeWidth: 2}),
      Plot.ruleX([origin - 0.5])
    ]
  });
}
```

```{ojs}
//| echo: false
viewof origin = Inputs.range([20, 40], {value: 30, step: 1, label: "Forecast origin (month)"})
```
````

**Residuals around a fitted line** (errors, least squares, model fit):

````markdown
```{ojs}
//| echo: false
//| label: fig-residuals
//| fig-cap: "Residuals are the vertical gaps between the points and the line; the best slope makes their squares smallest (illustrative data)"
{
  const pts = [[1, 1.2], [2, 2.1], [3, 2.8], [4, 4.3], [5, 4.9], [6, 6.2]]
    .map(([x, y]) => ({x, y, fit: slope * x}));
  const sse = d3.sum(pts, d => (d.y - d.fit) ** 2);
  return Plot.plot({
    caption: `Sum of squared residuals: ${sse.toFixed(2)}`,
    x: {domain: [0, 7]}, y: {domain: [0, 8]},
    marks: [
      Plot.link(pts, {x1: "x", y1: "y", x2: "x", y2: "fit", stroke: "orange", strokeWidth: 2}),
      Plot.line([{x: 0, y: 0}, {x: 7, y: 7 * slope}], {x: "x", y: "y", stroke: "steelblue", clip: true}),
      Plot.dot(pts, {x: "x", y: "y", fill: "currentColor"})
    ]
  });
}
```

```{ojs}
//| echo: false
viewof slope = Inputs.range([0, 2], {value: 0.5, step: 0.05, label: "Slope of the line"})
```
````

## Patterns that teach

| Idea | Widget |
|------|--------|
| A parameter's effect on a curve | `Inputs.range` + `Plot.line` of computed points |
| Sampling, randomness, convergence | A sample-size slider + histogram (`Plot.rectY` with `Plot.binX`) |
| Comparing cases | `Inputs.radio` or `Inputs.select` choosing which case to plot |
| Step-by-step algorithm | `Inputs.range` over the step number, show the state at that step |
| Quick self-check | `Inputs.radio` with options, then a cell showing "Correct" or a hint |
| A gap, error or split on data (a residual, a train/test split, a forecast with its interval) | A small inline series in `Plot.line`/`Plot.dot`, with `Plot.ruleX` for a split, `Plot.link` for a gap, `Plot.areaY` for an interval; no slider needed |

Compute data inline: `d3.range(-5, 5, 0.05).map(x => ({x, y: Math.sin(k * x)}))`.

## Rules (enforced by render_notes)

- At most 9 `{ojs}` cells per note, so at most 3 explorers. One or two good explorers beat many
  small ones.
- Graph first: in a run of `{ojs}` cells, a control cell (`viewof` without a Plot) may not
  come before the graph it drives.
- No TeX (`$...$`) anywhere in a cell; Unicode math only.
- Words the validator refuses anywhere in a cell, even in a label or string: `top`, `parent`,
  `frames`, `navigator`, `cookie`, `fetch`, `require`, and any `http://` or `https://` URL.
- Always `//| echo: false`: students see the widget, not the code.
- Inline data only. Not allowed: `FileAttachment`, `fetch`, `import`, `require`, URLs, storage,
  `window.parent`/`top`/`opener`, `postMessage`, `eval`, `Function`.
- Allowed cell options: `echo`, `label` (`fig-`), `fig-cap`, `fig-alt` (not shown for OJS: use
  `ariaLabel`), `panel`
  (`input`, `sidebar`, `fill`, `center`), `code-fold`.
- Put the explanation in prose next to the widget: what to try ("move λ below 1") and what to
  notice ("the vector shrinks but keeps its direction").
- Make sure the page still makes sense without JavaScript: the text must not depend on the
  widget to state a result.
