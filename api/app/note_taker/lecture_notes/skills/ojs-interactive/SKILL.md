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
that uses it re-runs. `Inputs`, `Plot` and `d3` are available without importing.

## Template: a slider that changes a plot

````markdown
```{ojs}
//| echo: false
viewof k = Inputs.range([0.2, 3], {value: 1, step: 0.1, label: "Stretch factor λ"})
```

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
````

## More templates

Each explorer is two cells: the inputs, then the plot. Several inputs fit in one cell with
`Inputs.form`. A cell in braces computes with `const` and ends with `return`. Data you make up
to illustrate an idea is your own example: say so in the caption ("illustrative data").

**Combining vectors** (span, linear combinations, bases, coordinates):

````markdown
```{ojs}
//| echo: false
viewof c = Inputs.form({
  a: Inputs.range([-2, 2], {value: 1, step: 0.1, label: "a"}),
  b: Inputs.range([-2, 2], {value: 1, step: 0.1, label: "b"})
})
```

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
    width: 420, aspectRatio: 1,
    x: {domain: [-6, 6]}, y: {domain: [-6, 6]},
    color: {legend: true},
    marks: [
      Plot.ruleX([0]), Plot.ruleY([0]),
      Plot.arrow(arrows, {x1: "x1", y1: "y1", x2: "x2", y2: "y2", stroke: "name", strokeWidth: 2})
    ]
  });
}
```
````

**A series split at a forecast origin** (train/test split, forecasts, prediction intervals):

````markdown
```{ojs}
//| echo: false
viewof origin = Inputs.range([20, 40], {value: 30, step: 1, label: "Forecast origin (month)"})
```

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
````

**Residuals around a fitted line** (errors, least squares, model fit):

````markdown
```{ojs}
//| echo: false
viewof slope = Inputs.range([0, 2], {value: 0.5, step: 0.05, label: "Slope of the line"})
```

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

- At most 6 `{ojs}` cells per note, so at most 3 explorers of two cells. One or two good
  explorers beat many small ones.
- Words the validator refuses anywhere in a cell, even in a label or string: `top`, `parent`,
  `frames`, `navigator`, `cookie`, `fetch`, `require`, and any `http://` or `https://` URL.
- Always `//| echo: false`: students see the widget, not the code.
- Inline data only. Not allowed: `FileAttachment`, `fetch`, `import`, `require`, URLs, storage,
  `window.parent`/`top`/`opener`, `postMessage`, `eval`, `Function`.
- Allowed cell options: `echo`, `label` (`fig-`), `fig-cap`, `fig-alt`, `panel`
  (`input`, `sidebar`, `fill`, `center`), `code-fold`.
- Put the explanation in prose next to the widget: what to try ("move λ below 1") and what to
  notice ("the vector shrinks but keeps its direction").
- Make sure the page still makes sense without JavaScript: the text must not depend on the
  widget to state a result.

## Layout

A sidebar of inputs next to the output:

````markdown
::: {.panel-sidebar}
```{ojs}
//| echo: false
viewof n = Inputs.range([10, 1000], {step: 10, value: 100, label: "Sample size"})
```
:::

::: {.panel-fill}
```{ojs}
//| echo: false
Plot.rectY(d3.range(n).map(() => d3.randomNormal()()), Plot.binX({y: "count"})).plot()
```
:::
````
