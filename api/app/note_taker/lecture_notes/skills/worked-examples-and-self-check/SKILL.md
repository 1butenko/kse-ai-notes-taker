---
name: worked-examples-and-self-check
description: Use in every concept section. Worked examples as step cards (`.steps`), "try it" tasks the student answers and checks (`.try-it` with a stepwise `.solution`), misconception warnings and short multiple-choice quizzes (`.quiz`) that make students think instead of just read.
---

# Worked examples and self-checks

Quarto docs: Callouts, collapse (quarto.org/docs/authoring/callouts.html#collapse), Theorems and
examples (quarto.org/docs/authoring/cross-references-divs.html).

Students learn from examples more than from definitions. Every concept section gets at least one.

## Worked example: step cards

Write every multi-step derivation or solution as `::: {.steps}`: one numbered list. The page
draws the steps as a numbered timeline (no frame): a numbered circle, a short bold title, one or
two lines saying what to do and why, and the step's formula on its own line. Never write steps as plain
paragraphs ("**Step 1.** ...").

```markdown
::: {#exm-2x2}
## Eigenvalues of a 2×2 matrix
Find the eigenvalues of $A = \begin{pmatrix} 2 & 1 \\ 1 & 2 \end{pmatrix}$.

::: {.steps}
1. **Set up.** An eigenvalue makes $A - \lambda I$ singular, so its determinant is zero.

   $$\det(A - \lambda I) = 0$$
2. **Expand.** Subtract $\lambda$ on the diagonal and take the 2×2 determinant.

   $$(2-\lambda)^2 - 1 = 0$$
3. **Solve.** Take the square root of both sides, then solve for $\lambda$.

   $$\lambda = 1 \quad\text{or}\quad \lambda = 3$$
4. **Check.** The eigenvalues add up to the trace and multiply to the determinant.

   $$1 + 3 = 4 = \operatorname{tr} A, \qquad 1 \cdot 3 = 3 = \det A$$
:::
:::
```

- Each step: `N. **Title.** why`, a blank line, then the display formula indented by 3 spaces
  under it. Two or more steps; nothing else inside `.steps` (`render_notes` checks).
- Name each step and say *why* it is the next move, not only what it is.
- End with a check (substitute back, a sanity check, units, a special case).
- Use the reading's own examples first, with their page cited in the example's text (not in a
  step). Add your own only to fill a gap, and mark it "(our example)".

## Try it: the student answers, then sees the solution

After a worked example, give a similar task as `::: {.try-it answer="..."}`. The page turns it
into a form field: your task text is the field's label, under it a math answer box that shows
typeset math as the student types (with a keypad for fractions, powers, roots and π, like Khan
Academy's) and notation hints. Check validates the value, so equivalent forms count (`1/2`,
`0.5`, `\frac{1}{2}`). "Show solution" appears only after a first attempt. The solution is an
explainer in numbered steps (`.steps`), never one line. Write the task as one or two short
paragraphs that end with what to find; the page adds the "Try it" title.

```markdown
::: {.try-it answer="2; 5"}
Find the eigenvalues of $B = \begin{pmatrix} 4 & 1 \\ 2 & 3 \end{pmatrix}$.

::: {.solution}
::: {.steps}
1. **Write the characteristic polynomial.** Eigenvalues are the roots of
   $\det(B - \lambda I)$.

   $$\det(B - \lambda I) = (4-\lambda)(3-\lambda) - 2 = \lambda^2 - 7\lambda + 10$$
2. **Factor.** Find two numbers that multiply to 10 and add to 7.

   $$\lambda^2 - 7\lambda + 10 = (\lambda - 2)(\lambda - 5)$$
3. **Read off the roots.** A product is zero only when a factor is.

   $$\lambda = 2 \quad\text{or}\quad \lambda = 5$$
:::
:::
:::
```

- `answer=`: the exact value or values, separated by `;` (order does not matter): numbers or
  expressions such as `1/2`, `\frac{1}{2}`, `2\sqrt{3}`, `\pi/4`, `-3.5`. Only tasks with a
  numeric answer get a `.try-it`; a "show that" or "explain" task stays a worked example.
- Exactly one `.solution`, written with `.steps`. Each step says what to do and why.
- No citation, link or file name in the task or the solution.
- Do not reveal the answer in the task text or around it.

## Misconceptions

When the reading warns about a mistake, or one is common, show it:

```markdown
::: {.callout-warning title="Common mistake"}
An eigenvector cannot be $0$, even though $A0 = \lambda 0$ for every $\lambda$.
:::
```

## Quizzes: check yourself

End each concept section, or the page, with a short quiz: 2 to 4 multiple-choice questions that
require recalling or applying the idea, not finding a sentence. The page shows it one question at
a time, like shadcn's Questionnaire: the student picks an answer, presses Check, sees whether it
was right and why, and gets a score at the end.

```markdown
::: {.quiz}
::: {.question}
Which of these is an eigenvector of $A = \begin{pmatrix} 2 & 0 \\ 0 & 3 \end{pmatrix}$?

- $\begin{pmatrix} 1 \\ 1 \end{pmatrix}$
- [$\begin{pmatrix} 0 \\ 1 \end{pmatrix}$]{.correct}
- $\begin{pmatrix} 0 \\ 0 \end{pmatrix}$

::: {.explanation}
$A \begin{pmatrix} 0 \\ 1 \end{pmatrix} = 3 \begin{pmatrix} 0 \\ 1 \end{pmatrix}$. The zero
vector is never an eigenvector, and $(1, 1)$ is sent to $(2, 3)$, which is not a multiple of it.
:::
:::

::: {.question}
What are the eigenvalues of a triangular matrix?

- [The entries on its diagonal]{.correct}
- The entries of its first row
- Always $0$ and $1$

::: {.explanation}
$\det(A - \lambda I)$ of a triangular matrix is the product of $(a_{ii} - \lambda)$.
:::
:::
:::
```

Rules (`render_notes` checks them):

- A `.quiz` holds only `.question` divs, 1 to 6 (2 to 4 is best). No heading or text inside it.
- Every `.question` has the same shape, in this order: the question (one short plain
  paragraph, math allowed), one list of 2 to 6 choices, then an `.explanation` div. Exactly one
  choice is wrapped in `[...]{.correct}`.
- No final period on a question or a choice, whatever it ends with (text or math): `What is
  the slope of $y = 2x + 1$?`, `- The horizontal coordinate $x$`. The explanation is prose and
  keeps its periods.
- A quiz with one question shows no counter and no Previous; prefer 2 to 4 questions.
- No citations (`[@r1, p. 3]`), cross-references (`@fig-…`), footnotes or links anywhere in a
  quiz: not in the question, a choice or the explanation. Cite the source in the section's
  text above the quiz instead.
- Write the explanation for every question: why the right answer is right and why the tempting
  wrong one is wrong. It shows after the student checks.
- Make the wrong choices plausible: the misconceptions above, a sign error, a confused
  definition. Never "all of the above", and no joke answers.
- Vary the position of the right answer.
- Only questions whose answer the readings support. If you are not sure, leave it out.

An `{ojs}` self-check (ojs-interactive) is for a question the student answers by exploring, such
as moving a slider; a plain multiple-choice question belongs in a `.quiz`.
