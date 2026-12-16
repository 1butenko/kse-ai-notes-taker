"""What the agent may write in a lecture note: an allowlist checked before every render.

The note's body is model-written Quarto Markdown and is rendered on the server, then shown in a
sandboxed iframe. Nothing in it may run on the server, read files, or reach outside the page:

- no metadata (the server writes the front matter), no shortcodes, no raw blocks or attributes;
- cells only `{mermaid}`, `{dot}` and `{ojs}`, with allowlisted options; other code is shown in
  a plain fence (```python);
- div, span and heading attributes from an allowlist; tiny inline HTML only;
- images: the note's own SVG assets, which are parsed and checked element by element, or
  `https://` images on the web (hot-linked) whose caption links their source;
- one `.hook` div (the opening motivation), before the first section heading;
- `.quiz` divs of `.question` divs, each with one list of choices and one `[...]{.correct}`;
- links only http(s), mailto and in-page anchors;
- OJS cells without network, storage or frame access (the sandbox and CSP contain the rest).

Each problem comes back with its line, so the agent can fix it and render again.
"""

import html
import re
from bisect import bisect_right
from dataclasses import dataclass
from urllib.parse import unquote
from xml.etree import ElementTree

from app.note_taker.lecture_notes.answers import AnswerError, parse_answer
from app.note_taker.lecture_notes.svg_layout import overlap_issues

MAX_BODY_BYTES = 300_000
# The line checks below are written to run in linear time (no backtracking regexes on a teacher's
# text); the cap is a second line of defence against slow input.
MAX_LINE_CHARS = 5_000
MAX_ASSET_BYTES = 200_000
MAX_DIAGRAMS = 20
# Three explorers of a graph, its toggles and its live caption.
MAX_OJS_CELLS = 9
MAX_WEB_IMAGES = 6
MAX_QUIZ_QUESTIONS = 6
MAX_CHOICES = 6
TAG_NAME = re.compile(r"</?([A-Za-z][\w-]*)")
ASSET_NAME = re.compile(r"^assets/[a-z0-9][a-z0-9-]{0,60}\.svg$")

CELLS = {"mermaid", "dot", "ojs"}
CELL_OPTIONS = {
    "label",
    "fig-cap",
    "fig-alt",
    "fig-width",
    "fig-height",
    "fig-align",
    "echo",
    "code-fold",
    "code-summary",
    "panel",
}
OPTION_PREFIXES = ("#|", "%%|", "//|")

CLASSES = {
    "callout-note",
    "callout-tip",
    "callout-important",
    "callout-warning",
    "callout-caution",
    "learning-goals",
    "hook",
    "quiz",
    "question",
    "explanation",
    "correct",
    "steps",
    "try-it",
    "solution",
    "summary",
    "test-yourself",
    "panel-tabset",
    "panel-sidebar",
    "panel-fill",
    "panel-center",
    "panel-input",
    "columns",
    "column",
    "column-margin",
    "column-body",
    "column-body-outset",
    "column-page",
    "column-page-inset",
    "column-screen-inset",
    "aside",
    "border",
    "unnumbered",
    "unlisted",
    "smaller",
    "lightbox",
    "nostretch",
    "mark",
    "underline",
    "smallcaps",
}
ID_PREFIXES = (
    "sec-",
    "fig-",
    "tbl-",
    "eq-",
    "thm-",
    "lem-",
    "cor-",
    "prp-",
    "def-",
    "exm-",
    "exr-",
    "cnj-",
    "rem-",
)
ATTRIBUTES = {
    "title",
    "collapse",
    "icon",
    "appearance",
    "width",
    "height",
    "fig-align",
    "fig-alt",
    "layout-ncol",
    "layout-nrow",
    "layout-valign",
    "tbl-colwidths",
    "group",
    "answer",
}
INLINE_HTML = {"kbd", "sub", "sup", "br", "details", "summary"}

SVG_ELEMENTS = {
    "svg",
    "g",
    "defs",
    "title",
    "desc",
    "path",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "text",
    "tspan",
    "marker",
    "linearGradient",
    "radialGradient",
    "stop",
    "clipPath",
    "mask",
    "pattern",
    "use",
    "symbol",
    "style",
    # SMIL animation; attributeName may not animate links or handlers (svg_issues).
    "animate",
    "animateTransform",
    "animateMotion",
    "set",
    "mpath",
}
ANIMATIONS = {"animate", "animateTransform", "animateMotion", "set"}

OJS_FORBIDDEN = re.compile(
    r"\b(?:FileAttachment|fetch|XMLHttpRequest|WebSocket|EventSource|importScripts|eval|"
    r"Function|postMessage|localStorage|sessionStorage|indexedDB|navigator|cookie|"
    r"opener|parent|top|frames|Worker|SharedWorker|require)\b|\bimport\s*\(|"
    r"\bimport\b[^;\n]*\bfrom\s*['\"]|document\.(?:write|domain|location)|window\.location|"
    r"\blocation\s*\.|\bhttps?://",
)
# A `$` that does not open a template-literal placeholder (`${...}`) is TeX that never renders.
OJS_TEX = re.compile(r"\$(?!\{)")
# A file name in the text: readings are cited by number, never named by file.
FILE_NAME = re.compile(r"\w\.(?:pdf|docx?|pptx?|xlsx?|qmd)\b", re.I)
MERMAID_FORBIDDEN = re.compile(r"^\s*(?:click\b|%%\{)", re.M)
DOT_FORBIDDEN = re.compile(r"\b(?:image|imagepath|shapefile|fontpath|fontnames)\s*=", re.I)
MATH_FORBIDDEN = re.compile(r"\\(?:input|include|href|url|require|unicode|class|cssId|style)\b")
BAD_SCHEME = re.compile(r"(?:javascript|vbscript|data|file|blob):", re.I)


@dataclass(frozen=True)
class Issue:
    line: int  # 1-based; 0 for the whole document or an asset
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.message}" if self.line else self.message


def parse_attributes(text: str) -> list[tuple[str, str]] | None:
    """Pandoc attribute tokens: ('class', x), ('id', x) or (key, value). None if not attributes."""
    tokens = re.findall(r"""\.[\w-]+|#[\w:.-]+|[\w-]+=(?:"[^"]*"|'[^']*'|[^\s"']+)|\S+""", text)
    found: list[tuple[str, str]] = []
    for token in tokens:
        if token.startswith("."):
            found.append(("class", token[1:]))
        elif token.startswith("#"):
            found.append(("id", token[1:]))
        elif "=" in token:
            key, _, value = token.partition("=")
            found.append((key, value.strip("\"'")))
        else:
            return None
    return found


def attribute_issues(line: int, attrs: list[tuple[str, str]]) -> list[Issue]:
    issues = []
    for kind, value in attrs:
        if kind == "class":
            if value not in CLASSES:
                issues.append(Issue(line, f"class .{value} is not allowed"))
        elif kind == "id":
            if not value.startswith(ID_PREFIXES) or not re.fullmatch(r"[\w-]+", value):
                issues.append(
                    Issue(line, f"id #{value} must start with one of {', '.join(ID_PREFIXES)}")
                )
        elif kind not in ATTRIBUTES:
            issues.append(Issue(line, f"attribute {kind}= is not allowed"))
        elif BAD_SCHEME.search(re.sub(r"\s+", "", unquote(html.unescape(value)))):
            issues.append(Issue(line, f"attribute {kind}= has an unsafe value"))
    return issues


def strip_code_spans(text: str) -> str:
    """Text with each inline code span replaced by a space.

    As in CommonMark, a run of n backticks opens a span that the next run of exactly n closes.
    Runs are paired through an index by length, so this is linear; the backreference regex
    (`+)(.+?)\\1 backtracks polynomially on long backtick runs.
    """
    runs = [(m.start(), m.end()) for m in re.finditer(r"`+", text)]
    by_length: dict[int, list[int]] = {}
    for index, (start, end) in enumerate(runs):
        by_length.setdefault(end - start, []).append(index)
    out, pos, index = [], 0, 0
    while index < len(runs):
        start, end = runs[index]
        same = by_length[end - start]
        later = bisect_right(same, index)
        if later == len(same):
            index += 1
            continue
        close = same[later]
        out += [text[pos:start], " "]
        pos, index = runs[close][1], close + 1
    out.append(text[pos:])
    return "".join(out)


def images(text: str) -> list[tuple[int, int, str, str]]:
    """(start, end, caption, target) of each Markdown image `![caption](target ...)`.

    The caption may hold links (`![Photo. Source: [Site](https://...)](https://.../a.jpg)`), so
    brackets are matched with one stack pass first; then each `![` is read in constant time
    plus the scan to its ')'. Linear, unlike a nested-bracket regex.
    """
    close: dict[int, int] = {}
    stack: list[int] = []
    for index, char in enumerate(text):
        if char == "[":
            stack.append(index)
        elif char == "]" and stack:
            close[stack.pop()] = index
    found = []
    pos = 0
    while (bang := text.find("![", pos)) != -1:
        end = close.get(bang + 1)
        if end is None or end + 1 >= len(text) or text[end + 1] != "(":
            pos = bang + 2
            continue
        stop = text.find(")", end + 2)
        if stop == -1:
            break  # no ')' further on, so no later image either
        words = text[end + 2 : stop].strip().lstrip("<").split(None, 1)
        target = words[0].rstrip(">") if words else ""
        found.append((bang, stop + 1, text[bang + 2 : end], target))
        pos = stop + 1
    return found


def html_tags(text: str) -> list[tuple[str, str]]:
    """(name, attributes) of each <tag ...> or </tag ...>, read up to the next '>'.

    Same result as re.findall(r"</?([A-Za-z][\\w-]*)([^>]*)>", text), without that regex's
    quadratic time on many '<' and no '>'.
    """
    tags = []
    pos = 0
    while (start := text.find("<", pos)) != -1:
        name = TAG_NAME.match(text, start)
        if not name:
            pos = start + 1
            continue
        end = text.find(">", name.end())
        if end == -1:
            break  # no '>' further on, so no later tag either
        tags.append((name[1], text[name.end() : end]))
        pos = end + 1
    return tags


def strip_inline(text: str) -> str:
    """Prose without inline code and math, which may hold braces and angle brackets."""
    text = strip_code_spans(text)
    return re.sub(r"\$\$.+?\$\$|\$[^$\n]+?\$", " ", text)


def cell_issues(kind: str, start: int, lines: list[str]) -> list[Issue]:
    issues = []
    code = []
    for offset, raw in enumerate(lines, start=start + 1):
        stripped = raw.strip()
        if stripped.startswith(OPTION_PREFIXES):
            option = stripped.split("|", 1)[1].strip()
            key, _, value = option.partition(":")
            key, value = key.strip(), value.strip().strip("\"'")
            if key not in CELL_OPTIONS:
                issues.append(Issue(offset, f"cell option {key!r} is not allowed"))
            elif key == "label" and not re.fullmatch(r"fig-[\w-]+", value):
                issues.append(Issue(offset, "a cell label must look like fig-name"))
            continue
        code.append(raw)
    body = "\n".join(code)
    if kind == "ojs" and OJS_TEX.search(body):
        issues.append(
            Issue(
                start,
                "no TeX ($...$) in a graph or its text: OJS output is not typeset. Write math in "
                "Unicode: x², −1, ≠, ≤, √2, π",
            )
        )
    pattern = {"ojs": OJS_FORBIDDEN, "mermaid": MERMAID_FORBIDDEN, "dot": DOT_FORBIDDEN}[kind]
    if match := pattern.search(body):
        what = match.group(0).strip()
        issues.append(
            Issue(start, f"{{{kind}}} cell uses {what!r}, which is not allowed (see the skill)")
        )
    return issues


def validate_body(
    body: str, assets: dict[str, bytes] | None = None, web_images: set[str] | None = None
) -> list[Issue]:
    """Problems in a note's body (the .qmd without front matter) and its SVG assets.

    `web_images`: the `https://` images the agent checked in this run (`check_image`); others
    are refused. None (a teacher's edit) allows any `https://` image with a source link."""
    assets = assets or {}
    issues: list[Issue] = []
    if len(body.encode()) > MAX_BODY_BYTES:
        return [Issue(0, f"the note is over {MAX_BODY_BYTES // 1000} KB; shorten it")]
    long_lines = [
        Issue(n, f"this line is over {MAX_LINE_CHARS:,} characters; break it up")
        for n, line in enumerate(body.splitlines(), start=1)
        if len(line) > MAX_LINE_CHARS
    ]
    if long_lines:
        return long_lines

    # Reference-style link definitions ([x]: target) are checked like inline links.
    for number, target in (
        (n, m[1])
        for n, line in enumerate(body.splitlines(), start=1)
        if (m := re.match(r"^\s{0,3}\[(?!\^)[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)", line))
    ):
        if not re.match(r"(?:https?://|mailto:|#)", target):
            issues.append(Issue(number, f"link {target!r}: only http(s), mailto and # links"))

    lines = body.splitlines()
    fence: str | None = None
    cell: str | None = None
    cell_start = 0
    cell_lines: list[str] = []
    in_math = False
    diagrams = ojs = web = hooks = 0
    heading_seen = False
    for number, line in enumerate(lines, start=1):
        match = re.match(r"(`{3,}|~{3,})(.*)", line.lstrip())
        if fence:
            if (
                match
                and match[1][0] == fence[0]
                and len(match[1]) >= len(fence)
                and not match[2].strip()
            ):
                if cell:
                    issues += cell_issues(cell, cell_start, cell_lines)
                fence, cell, cell_lines = None, None, []
            elif cell:
                cell_lines.append(line)
            continue
        if match:
            fence, info = match[1], match[2].strip()
            braced = re.fullmatch(r"\{\s*([\w-]+)\s*\}", info)
            if braced and braced[1] in CELLS:
                cell, cell_start = braced[1], number
                if cell == "ojs":
                    ojs += 1
                else:
                    diagrams += 1
            elif info.startswith("{") or not re.fullmatch(r"[\w+.#-]*", info):
                issues.append(
                    Issue(
                        number,
                        "only {mermaid}, {dot} and {ojs} cells are allowed; show other code in a "
                        "plain fence such as ```python",
                    )
                )
            continue
        if not in_math:
            issues += opening_issues(number, line.strip(), heading_seen, hooks)
            heading_seen = heading_seen or line.startswith("## ") or line.strip() == "##"
            hooks += bool(is_hook(line.strip()))
            for _, _, _, target in images(strip_inline(line)):
                if not target.startswith("https://"):
                    continue
                web += 1
                if web_images is not None and target not in web_images:
                    issues.append(
                        Issue(
                            number,
                            f"image {target!r} was not checked: call check_image for it and use "
                            "the Markdown it returns",
                        )
                    )
        if in_math or "$$" in line.replace("\\$", ""):
            # Display math may span lines; braces in it ({t=1}) are TeX, not attributes.
            visible, in_math = outside_math(line, in_math)
            if MATH_FORBIDDEN.search(line):
                issues.append(Issue(number, "this TeX command is not allowed"))
            issues += line_issues(number, visible, assets) if visible.strip() else []
            continue
        issues += line_issues(number, line, assets)
    if fence:
        issues.append(Issue(len(lines), "a code fence is never closed"))
    if diagrams > MAX_DIAGRAMS:
        issues.append(Issue(0, f"at most {MAX_DIAGRAMS} diagrams per note"))
    if ojs > MAX_OJS_CELLS:
        issues.append(Issue(0, f"at most {MAX_OJS_CELLS} {{ojs}} cells per note"))
    if web > MAX_WEB_IMAGES:
        issues.append(Issue(0, f"at most {MAX_WEB_IMAGES} images from the web per note"))

    issues += quiz_issues(lines)
    issues += block_issues(lines)
    issues += ojs_order_issues(lines)
    issues += file_name_issues(lines)
    for name, data in assets.items():
        issues += [Issue(0, f"{name}: {problem}") for problem in svg_issues(name, data)]
    return issues


CHOICE = re.compile(r"^(?:[-*+]|\d+[.)])\s(.*)$")
CODE_FENCE = re.compile(r"(`{3,}|~{3,})(.*)")


def div_fence(line: str) -> str | None:
    """The info of a `:::` div fence (`{.quiz}` in `::: {.quiz} :::`), "" when it closes a div,
    None when the line is no fence. String methods, not a regex: no slow backtracking."""
    if not line.startswith(":::"):
        return None
    return line.lstrip(":").strip().rstrip(":").rstrip()


def code_fence(line: str) -> re.Match[str] | None:
    """A code fence (``` or ~~~) after any indent: its marker in [1], the rest in [2]."""
    return CODE_FENCE.match(line.lstrip())


# What a quiz may not hold: citations and cross-references (@key), footnotes ([^1], ^[...]) and
# links. A citation also pulls the quiz out of the text column (Quarto widens its parent).
QUIZ_REFERENCE = re.compile(r"(?<![\w.])@[A-Za-z_]|\[\^|\^\[|\]\(|<(?:https?|mailto):|https?://")


def div_classes(info: str) -> set[str]:
    """The classes of a div fence's info: `{.quiz}`, `.quiz` or a bare `quiz`."""
    info = info.strip()
    if info.startswith("{") and info.endswith("}"):
        info = info[1:-1]
    found = re.findall(r"(?:^|\s)\.([\w-]+)", info)
    return set(found) if found else ({info} if re.fullmatch(r"[\w-]+", info) else set())


def quiz_issues(lines: list[str]) -> list[Issue]:
    """A `.quiz` holds only `.question` divs (1 to 6); a question is its text, one list of 2 to 6
    choices with exactly one `[...]{.correct}`, and an optional `.explanation` div. Nothing in a
    quiz cites, links or has a footnote."""
    issues: list[Issue] = []
    stack: list[set[str]] = []
    fence: str | None = None
    quiz: dict | None = None  # {"line", "questions"}
    question: dict | None = None  # {"line", "choices", "correct", "lists", "in_list"}

    def close_question() -> None:
        if not question:
            return
        where = question["line"]
        if question["lists"] != 1:
            issues.append(Issue(where, "a .question needs exactly one list: its choices"))
        if not 2 <= question["choices"] <= MAX_CHOICES:
            issues.append(Issue(where, f"a .question needs 2 to {MAX_CHOICES} choices"))
        if question["correct"] != 1:
            issues.append(
                Issue(where, "mark exactly one choice of a .question as [the choice]{.correct}")
            )

    for number, line in enumerate(lines, start=1):
        code = code_fence(line)
        if fence:
            if code and code[1][0] == fence[0] and len(code[1]) >= len(fence):
                fence = None
            continue
        if code:
            fence = code[1]
            continue

        div = div_fence(line)
        if div:
            classes = div_classes(div)
            inside = stack[-1] if stack else set()
            if "quiz" in classes:
                if quiz:
                    issues.append(Issue(number, "a .quiz cannot hold another .quiz"))
                quiz = {"line": number, "questions": 0}
            elif "question" in classes:
                if "quiz" not in inside:
                    issues.append(Issue(number, "a .question goes directly inside a .quiz"))
                else:
                    quiz["questions"] += 1  # type: ignore[index]
                question = {
                    "line": number,
                    "choices": 0,
                    "correct": 0,
                    "lists": 0,
                    "in_list": False,
                }
            elif "explanation" in classes:
                if "question" not in inside:
                    issues.append(Issue(number, "an .explanation goes inside a .question"))
            elif "quiz" in inside:
                issues.append(Issue(number, "a .quiz holds only .question divs"))
            stack.append(classes)
            continue
        if div is not None:
            closed = stack.pop() if stack else set()
            if "question" in closed:
                close_question()
                question = None
            elif "quiz" in closed and quiz:
                if not 1 <= quiz["questions"] <= MAX_QUIZ_QUESTIONS:
                    issues.append(
                        Issue(quiz["line"], f"a .quiz needs 1 to {MAX_QUIZ_QUESTIONS} questions")
                    )
                quiz = None
            continue

        top = stack[-1] if stack else set()
        if any(classes & {"quiz", "try-it"} for classes in stack) and QUIZ_REFERENCE.search(
            strip_inline(line)
        ):
            issues.append(
                Issue(
                    number,
                    "no citations, cross-references, footnotes or links in a .quiz or .try-it: "
                    "write the task, question, choices and explanation as plain text, and cite in "
                    "the text above it",
                )
            )
        if "quiz" in top and line.strip():
            issues.append(Issue(number, "a .quiz holds only .question divs; move this into one"))
        if "question" in top and question is not None and paragraph_end(lines, number):
            text = CHOICE.match(line)
            if ends_with_period(text[1] if text else line):
                issues.append(
                    Issue(
                        number,
                        "a question or choice never ends with a period, not even after math: "
                        "drop the final '.'",
                    )
                )
        if "question" in top and question is not None:
            choice = CHOICE.match(line)
            if choice:
                if not question["in_list"]:
                    question["lists"] += 1
                    question["in_list"] = True
                question["choices"] += 1
                question["correct"] += "{.correct}" in choice[1]
            elif line.strip() and not line.startswith((" ", "\t")):
                question["in_list"] = False
        elif "{.correct}" in line:
            issues.append(Issue(number, "[...]{.correct} marks a choice in a .question's list"))
    return issues


def walk(lines: list[str]):
    """Each line outside fenced code as (number, line, stack, div): `stack` holds the classes of
    the open divs (outermost first) before this line; `div` is the fence's (classes, info) when
    the line opens a div, ("close", "") when it closes one, else None."""
    stack: list[set[str]] = []
    fence: str | None = None
    for number, line in enumerate(lines, start=1):
        code = code_fence(line)
        if fence:
            if code and code[1][0] == fence[0] and len(code[1]) >= len(fence):
                fence = None
            continue
        if code:
            fence = code[1]
            continue
        div = div_fence(line)
        before = list(stack)
        if div:
            stack.append(div_classes(div))
            yield number, line, before, (stack[-1], div)
        elif div is not None:
            if stack:
                stack.pop()
            yield number, line, before, ("close", "")
        else:
            yield number, line, before, None


ORDERED_ITEM = re.compile(r"^\d+[.)]\s+\S")
ANSWER = re.compile(r"""\banswer\s*=\s*(?:"([^"]*)"|'([^']*)'|(\S+?))\s*[}\s]""")


def block_issues(lines: list[str]) -> list[Issue]:
    """`.steps` is one ordered list of steps; a `.try-it` has an `answer=` the page can check
    and exactly one `.solution`; a `.solution` goes only in a `.try-it`; `answer=` only on a
    `.try-it`."""
    issues: list[Issue] = []
    steps: list[dict] = []  # open .steps: {"line", "items"}
    tries: list[dict] = []  # open .try-it: {"line", "solutions"}
    for number, line, stack, div in walk(lines):
        top = stack[-1] if stack else set()
        if div and div[0] != "close":
            classes, info = div
            has_answer = re.search(r"\banswer\s*=", info) is not None
            if has_answer and "try-it" not in classes:
                issues.append(Issue(number, "answer= goes only on a .try-it"))
            if "try-it" in classes:
                found = ANSWER.search(info + " ")
                if not found:
                    issues.append(
                        Issue(number, 'a .try-it needs its answer: ::: {.try-it answer="2; 5"}')
                    )
                else:
                    try:
                        parse_answer(next(g for g in found.groups() if g is not None))
                    except AnswerError as error:
                        issues.append(
                            Issue(
                                number,
                                f"the .try-it answer cannot be checked ({error}); use numbers or "
                                "expressions such as 1/2, \\frac{1}{2}, 2\\sqrt{3}, \\pi/4, "
                                "separated by ;",
                            )
                        )
                tries.append({"line": number, "solutions": 0, "classes": classes})
            if "solution" in classes:
                if "try-it" not in top:
                    issues.append(Issue(number, "a .solution goes directly inside a .try-it"))
                elif tries:
                    tries[-1]["solutions"] += 1
            if "steps" in classes:
                steps.append({"line": number, "items": 0, "classes": classes})
            elif "steps" in top:
                issues.append(Issue(number, "a .steps holds only its numbered list"))
            continue
        if div:  # a closing fence: which div ends is the last one opened
            closing = stack[-1] if stack else set()
            if "steps" in closing and steps:
                block = steps.pop()
                if block["items"] < 2:
                    issues.append(
                        Issue(block["line"], "a .steps needs a numbered list of 2 or more steps")
                    )
            if "try-it" in closing and tries:
                block = tries.pop()
                if block["solutions"] != 1:
                    issues.append(Issue(block["line"], "a .try-it needs exactly one .solution div"))
            continue
        if "steps" in top and steps and line.strip():
            if ORDERED_ITEM.match(line):
                steps[-1]["items"] += 1
            elif not line.startswith((" ", "\t")):
                issues.append(
                    Issue(
                        number,
                        "a .steps holds only a numbered list (1. **Title.** why, then the "
                        "formula indented under it)",
                    )
                )
    return issues


def is_graph(cell: dict) -> bool:
    """An {ojs} cell that draws: a Plot, or a cell with a `fig-` label."""
    return "Plot." in cell["text"] or re.search(r"//\|\s*label:\s*fig-", cell["text"]) is not None


def is_control(cell: dict) -> bool:
    """An {ojs} cell that only defines an input (`viewof`) and draws nothing."""
    return re.search(r"^\s*viewof\b", cell["text"], re.M) is not None and not is_graph(cell)


def ojs_order_issues(lines: list[str]) -> list[Issue]:
    """In each run of {ojs} cells with nothing but blank lines between them, the graph comes
    first: a control cell (`viewof` without a Plot) may not come before the run's first graph
    (a cell that draws a Plot or has a `fig-` label)."""
    issues: list[Issue] = []
    runs: list[list[dict]] = []
    cell: dict | None = None
    last_end = -2
    fence: str | None = None
    for number, line in enumerate(lines, start=1):
        code = code_fence(line)
        if fence:
            closes = code and code[1][0] == fence[0] and len(code[1]) >= len(fence)
            if closes and not code[2].strip():
                if cell is not None:
                    gap = lines[last_end : cell["line"] - 1] if last_end >= 0 else ["x"]
                    if runs and all(not g.strip() for g in gap):
                        runs[-1].append(cell)
                    else:
                        runs.append([cell])
                    last_end = number
                fence, cell = None, None
            elif cell is not None:
                cell["text"] += line + "\n"
            continue
        if code:
            fence = code[1]
            if re.fullmatch(r"\{\s*ojs\s*\}", code[2].strip()):
                cell = {"line": number, "text": ""}
    for run in runs:
        graphs = [i for i, c in enumerate(run) if is_graph(c)]
        if not graphs:
            continue
        for c in run[: graphs[0]]:
            if is_control(c):
                issues.append(
                    Issue(
                        c["line"],
                        "the graph comes first: move this control cell below the graph it drives",
                    )
                )
    return issues


def file_name_issues(lines: list[str], names: tuple[str, ...] = ()) -> list[Issue]:
    """No file names in the text (outside code and web links): readings are cited by number.
    `names`: the lecture's reading files, also refused without their extension."""
    issues: list[Issue] = []
    stems = [n.lower() for n in names if len(n) >= 4]
    for number, line, _, div in walk(lines):
        if div:
            continue
        prose = re.sub(r"https?://\S+", " ", strip_inline(line))
        lowered = prose.lower()
        if FILE_NAME.search(prose) or any(stem in lowered for stem in stems):
            issues.append(
                Issue(
                    number,
                    "no file names in the note: cite the reading as [@r1, p. 3], which shows as "
                    "a small number",
                )
            )
    return issues


def paragraph_end(lines: list[str], number: int) -> bool:
    """Whether line `number` (1-based) ends its paragraph or list item: the next line is blank, a
    new list item, a div fence or the end."""
    if not lines[number - 1].strip():
        return False
    if number >= len(lines):
        return True
    following = lines[number]
    return (
        not following.strip()
        or CHOICE.match(following) is not None
        or following.lstrip().startswith(":::")
    )


def ends_with_period(text: str) -> bool:
    """`text.`, `$x$.` or `$x.$`, also inside the `[...]{.correct}` span."""
    text = text.rstrip()
    text = text.removesuffix("]{.correct}").rstrip()
    text = text.rstrip("$").rstrip()
    return text.endswith(".") and not text.endswith("..")


def is_hook(stripped: str) -> bool:
    """A div fence that opens the `.hook` (the page's motivation)."""
    return stripped.startswith(":::") and re.search(r"\.hook\b", stripped) is not None


def opening_issues(number: int, stripped: str, heading_seen: bool, hooks: int) -> list[Issue]:
    """The hook opens the page: one per note, before the first `##` section."""
    if not is_hook(stripped):
        return []
    if hooks:
        return [Issue(number, "only one .hook per note")]
    if heading_seen:
        return [Issue(number, "the .hook opens the page: put it before the first ## heading")]
    return []


def outside_math(line: str, in_math: bool) -> tuple[str, bool]:
    """The parts of a line outside display math (`$$ ... $$`), and whether math continues on the
    next line."""
    parts = line.replace("\\$", "  ").split("$$")
    visible = []
    for index, part in enumerate(parts):
        if not in_math:
            visible.append(part)
        if index < len(parts) - 1:
            in_math = not in_math
    return " ".join(visible), in_math


def line_issues(number: int, line: str, assets: dict[str, bytes]) -> list[Issue]:
    issues = []
    if line.strip() in ("---", "..."):
        return [Issue(number, "metadata blocks are not allowed; use *** for a horizontal rule")]
    if re.search(r"\{\{\s*[<%]", line):
        issues.append(Issue(number, "shortcodes ({{< >}}) are not allowed"))
    if re.search(r"\{\s*=", line):
        issues.append(Issue(number, "raw blocks and attributes ({=html}) are not allowed"))
    if MATH_FORBIDDEN.search(line):
        issues.append(Issue(number, "this TeX command is not allowed"))

    prose = strip_inline(line)
    # A div fence (::: {.callout-note}, ::: aside), read with str methods: the regex for it,
    # ^\s*:{3,}\s*(.*?)\s*:*\s*$, backtracks polynomially on long runs of spaces.
    fenced = prose.strip()
    div = fenced.lstrip(":").strip().rstrip(":").strip() if fenced.startswith(":::") else ""
    if div:
        inner = div[1:-1] if div.startswith("{") and div.endswith("}") else div
        attrs = parse_attributes(
            inner if inner.startswith(("{", ".", "#")) or "=" in inner else "." + inner
        )
        if attrs is None:
            issues.append(Issue(number, f"cannot read the div attributes {div!r}"))
        else:
            issues += attribute_issues(number, attrs)
        return issues

    # Attribute blocks after headings, spans, images and table captions: {#sec-x}, {.aside}.
    for block in re.findall(r"\{([^{}]*)\}", prose):
        attrs = parse_attributes(block)
        if attrs and (
            block.strip().startswith((".", "#")) or any(k not in ("class", "id") for k, _ in attrs)
        ):
            issues += attribute_issues(number, attrs)

    # The scanned character classes leave out the opening character ('[', '(' and '<'), so a
    # failed match never rescans text where the next attempt starts: linear, not quadratic.
    found = images(prose)
    for _, _, caption, path in found:
        if path.startswith("https://"):
            if not re.search(r"\]\(\s*<?https?://", caption):
                issues.append(
                    Issue(
                        number,
                        f"image {path!r}: add its source to the caption, as "
                        "'Source: [page title](https://page-url)'",
                    )
                )
        elif not ASSET_NAME.fullmatch(path):
            issues.append(
                Issue(
                    number,
                    f"image {path!r}: use your own assets/<name>.svg files, or an https:// image "
                    "with its source in the caption",
                )
            )
        elif path not in assets:
            issues.append(Issue(number, f"image {path!r} does not exist in /notes/assets/"))
    # Links outside images and inside their captions: drop each image's own target.
    parts, pos = [], 0
    for start, end, caption, _ in found:
        parts += [prose[pos:start], " ", caption, " "]
        pos = end
    without_images = "".join([*parts, prose[pos:]])
    for target in re.findall(r"\]\(\s*<?([^)\s>]+)", without_images):
        if not re.match(r"(?:https?://|mailto:|#)", target):
            issues.append(Issue(number, f"link {target!r}: only http(s), mailto and # links"))

    without_autolinks = re.sub(r"<(?:https?|mailto):[^<>\s]+>", " ", prose)
    for tag, attrs in html_tags(without_autolinks):
        if tag.lower() not in INLINE_HTML or attrs.strip(" /"):
            issues.append(Issue(number, f"HTML <{tag}> is not allowed; use Markdown"))
    if re.search(r"<[!?]", without_autolinks):
        issues.append(Issue(number, "HTML comments and declarations are not allowed"))
    return issues


def local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def svg_issues(name: str, data: bytes) -> list[str]:
    if not ASSET_NAME.fullmatch(name):
        return ["asset names must look like assets/<lowercase-name>.svg"]
    if len(data) > MAX_ASSET_BYTES:
        return [f"over {MAX_ASSET_BYTES // 1000} KB"]
    text = data.decode("utf-8", errors="replace")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.I):
        return ["DOCTYPE and ENTITY declarations are not allowed"]
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        return [f"not valid XML: {error}"]
    if local_name(root.tag) != "svg":
        return ["the root element must be <svg>"]
    problems = []
    for element in root.iter():
        tag = local_name(element.tag)
        if tag not in SVG_ELEMENTS:
            problems.append(f"<{tag}> is not allowed")
            continue
        for key, value in element.attrib.items():
            attr = local_name(key)
            flat = re.sub(r"\s+", "", unquote(html.unescape(value)))
            if attr.lower().startswith("on"):
                problems.append(f"<{tag} {attr}> event handlers are not allowed")
            elif attr == "href" and not value.startswith("#"):
                problems.append(f"<{tag} href> may only point inside the SVG (#id)")
            elif (
                tag in ANIMATIONS
                and attr == "attributeName"
                and (
                    value.strip().lower().rsplit(":", 1)[-1] == "href"
                    or value.strip().lower().startswith("on")
                )
            ):
                problems.append(f"<{tag}> may not animate {value}")
            elif BAD_SCHEME.search(flat) or re.search(r"url\((?!['\"]?#)", flat, re.I):
                problems.append(f"<{tag} {attr}> has an external or active value")
        if tag == "style" and element.text:
            css = re.sub(r"\s+", "", element.text)
            if (
                "@import" in css
                or re.search(r"url\((?!['\"]?#)", css, re.I)
                or "expression(" in css
            ):
                problems.append("<style> may not import or load anything")
    if not problems:
        problems += overlap_issues(root)
    return problems
