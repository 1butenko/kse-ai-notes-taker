"""The answer of a "Try it" task (`::: {.try-it answer="..."}`): one to six values separated by
`;`, each a number or a small expression in plain or LaTeX notation (`1/2`, `\\frac{1}{2}`,
`2\\sqrt{3}`, `\\pi/4`, `-3.5`).

The page checks the student's answer with the same grammar (`templates/notes-head.html`,
`parseValue`); this copy refuses an answer the page could not read. No `eval`, linear in the
input length.
"""

from __future__ import annotations

import math
import re

MAX_VALUES = 6
MAX_CHARS = 200

_REWRITES = [
    (r"\\left|\\right|\\,|\\;|\\!|\s+", ""),
    (r"\\cdot|\\times|·|×", "*"),
    (r"\\div|÷|:", "/"),
    (r"\\pi|pi|π", "π"),
    (r"\\sqrt|sqrt|√", "√"),
    (r"\\frac|\\dfrac|\\tfrac", "F"),
    (r"−|–", "-"),
]


class AnswerError(ValueError):
    pass


def normalize(text: str) -> str:
    for pattern, replacement in _REWRITES:
        text = re.sub(pattern, replacement, text)
    return text


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def peek(self) -> str:
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def take(self, char: str) -> bool:
        if self.peek() == char:
            self.pos += 1
            return True
        return False

    def parse(self) -> float:
        value = self.expr()
        if self.pos != len(self.text):
            raise AnswerError(f"unexpected {self.peek()!r}")
        return value

    def expr(self) -> float:
        value = self.term()
        while True:
            if self.take("+"):
                value += self.term()
            elif self.take("-"):
                value -= self.term()
            else:
                return value

    def term(self) -> float:
        value = self.unary()
        while True:
            if self.take("*"):
                value *= self.unary()
            elif self.take("/"):
                divisor = self.unary()
                if divisor == 0:
                    raise AnswerError("division by zero")
                value /= divisor
            elif self.peek() and self.peek() in "0123456789.π√F({":
                value *= self.power()  # implicit product: 2π, 2√3, 3(1+x)
            else:
                return value

    def unary(self) -> float:
        if self.take("-"):
            return -self.unary()
        if self.take("+"):
            return self.unary()
        return self.power()

    def power(self) -> float:
        base = self.atom()
        if self.take("^"):
            exponent = self.unary()
            try:
                return float(base**exponent)
            except (OverflowError, ZeroDivisionError, TypeError) as error:
                raise AnswerError("power out of range") from error
        return base

    def group(self) -> float:
        if self.take("{"):
            value = self.expr()
            if not self.take("}"):
                raise AnswerError("missing }")
            return value
        return self.atom()

    def atom(self) -> float:
        char = self.peek()
        if char == "(":
            self.pos += 1
            value = self.expr()
            if not self.take(")"):
                raise AnswerError("missing )")
            return value
        if char == "{":
            return self.group()
        if char == "π":
            self.pos += 1
            return math.pi
        if char == "√":
            self.pos += 1
            value = self.group()
            if value < 0:
                raise AnswerError("square root of a negative number")
            return math.sqrt(value)
        if char == "F":
            self.pos += 1
            top, bottom = self.group(), self.group()
            if bottom == 0:
                raise AnswerError("division by zero")
            return top / bottom
        match = re.compile(r"\d+(?:\.\d*)?|\.\d+").match(self.text, self.pos)
        if match:
            self.pos = match.end()
            return float(match[0])
        raise AnswerError(f"expected a number at {char!r}" if char else "the answer is incomplete")


def parse_value(text: str) -> float:
    """One value; `,` between digits is a decimal comma."""
    text = normalize(text)
    text = re.sub(r"^[A-Za-zα-ωΑ-Ω_]\w*=", "", text)  # "x = 5"
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    if not text:
        raise AnswerError("empty value")
    value = _Parser(text).parse()
    if not math.isfinite(value):
        raise AnswerError("not a finite number")
    return value


def parse_answer(text: str) -> list[float]:
    """The `answer=` of a try-it: values separated by `;`."""
    if len(text) > MAX_CHARS:
        raise AnswerError(f"over {MAX_CHARS} characters")
    parts = [part for part in text.split(";") if part.strip()]
    if not 1 <= len(parts) <= MAX_VALUES:
        raise AnswerError(f"give 1 to {MAX_VALUES} values separated by ;")
    return [parse_value(part) for part in parts]
