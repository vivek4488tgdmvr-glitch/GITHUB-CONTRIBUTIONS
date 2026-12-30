"""Lexer, recursive-descent parser, and evaluator for log filter expressions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from .errors import FilterSyntaxError
from .models import LogRecord, is_missing, resolve_field
from .parsers import parse_timestamp


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    value: Any
    pos: int


_KEYWORD_OPS = {
    "and": "AND",
    "or": "OR",
    "not": "NOT",
    "in": "IN",
    "contains": "CONTAINS",
    "icontains": "ICONTAINS",
    "startswith": "STARTSWITH",
    "endswith": "ENDSWITH",
    "exists": "EXISTS",
    "missing": "MISSING",
}

_TWO_CHAR_OPS = {
    "==": "EQ",
    "!=": "NE",
    ">=": "GE",
    "<=": "LE",
    "&&": "AND",
    "||": "OR",
    "~*": "IREGEX",
}

_ONE_CHAR_OPS = {
    ">": "GT",
    "<": "LT",
    "~": "REGEX",
    "!": "NOT",
    "(": "LPAREN",
    ")": "RPAREN",
    "[": "LBRACKET",
    "]": "RBRACKET",
    ",": "COMMA",
}

_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    '"': '"',
    "'": "'",
}


def tokenize(expr: str) -> list[Token]:
    """Tokenize a filter expression string into a stream of Tokens."""
    tokens: list[Token] = []
    i = 0
    n = len(expr)

    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue

        two = expr[i : i + 2]
        if two in _TWO_CHAR_OPS:
            tokens.append(Token(_TWO_CHAR_OPS[two], two, i))
            i += 2
            continue

        if ch in _ONE_CHAR_OPS:
            tokens.append(Token(_ONE_CHAR_OPS[ch], ch, i))
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            start = i
            i += 1
            chars: list[str] = []
            closed = False
            while i < n:
                cur = expr[i]
                if cur == "\\":
                    i += 1
                    if i >= n:
                        raise FilterSyntaxError("unterminated escape sequence in string literal", i)
                    esc = expr[i]
                    chars.append(_ESCAPES.get(esc, esc))
                    i += 1
                    continue
                if cur == quote:
                    closed = True
                    i += 1
                    break
                chars.append(cur)
                i += 1
            if not closed:
                raise FilterSyntaxError("unterminated string literal", start)
            tokens.append(Token("STRING", "".join(chars), start))
            continue

        # Numbers (including optional leading '-' when followed by digit)
        if ch.isdigit() or (ch == "-" and i + 1 < n and expr[i + 1].isdigit()):
            start = i
            match = re.match(r"-?\d+(?:\.\d+)?", expr[i:])
            assert match is not None
            raw_num = match.group(0)
            i += len(raw_num)
            # Ensure number isn't glued to identifier characters like 404abc
            if i < n and (expr[i].isalpha() or expr[i] == "_"):
                raise FilterSyntaxError(f"invalid number token near {expr[start:i + 1]!r}", start)
            val: int | float = float(raw_num) if "." in raw_num else int(raw_num)
            tokens.append(Token("NUMBER", val, start))
            continue

        # Identifiers / dotted field paths / keywords / booleans / null
        if ch.isalpha() or ch in ("_", "@"):
            start = i
            while i < n and (expr[i].isalnum() or expr[i] in ("_", ".", "-", "@")):
                i += 1
            word = expr[start:i]
            lower = word.lower()
            if lower in _KEYWORD_OPS:
                tokens.append(Token(_KEYWORD_OPS[lower], lower, start))
            elif lower == "true":
                tokens.append(Token("BOOL", True, start))
            elif lower == "false":
                tokens.append(Token("BOOL", False, start))
            elif lower in ("null", "none"):
                tokens.append(Token("NULL", None, start))
            else:
                tokens.append(Token("IDENT", word, start))
            continue

        raise FilterSyntaxError(f"unexpected character {ch!r}", i)

    tokens.append(Token("EOF", None, n))
    return tokens


Predicate = Callable[[LogRecord], bool]


def _coerce_datetime_pair(lhs: Any, rhs: Any) -> tuple[Any, Any]:
    if isinstance(lhs, datetime) and isinstance(rhs, str):
        parsed = parse_timestamp(rhs)
        if parsed is not None:
            return lhs, parsed
    if isinstance(rhs, datetime) and isinstance(lhs, str):
        parsed = parse_timestamp(lhs)
        if parsed is not None:
            return parsed, rhs
    return lhs, rhs


def _is_real_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _compare_order(lhs: Any, rhs: Any, op: str) -> bool:
    if is_missing(lhs) or lhs is None or rhs is None:
        return False
    lhs, rhs = _coerce_datetime_pair(lhs, rhs)
    if _is_real_number(lhs) and _is_real_number(rhs):
        pass
    elif type(lhs) is not type(rhs):
        # Allow datetime vs datetime subclasses cleanly; avoid TypeError on str vs int
        if not (isinstance(lhs, datetime) and isinstance(rhs, datetime)):
            return False

    try:
        if op == "GT":
            return bool(lhs > rhs)
        if op == "GE":
            return bool(lhs >= rhs)
        if op == "LT":
            return bool(lhs < rhs)
        if op == "LE":
            return bool(lhs <= rhs)
    except TypeError:
        return False
    return False


def _compare_equal(lhs: Any, rhs: Any) -> bool:
    if is_missing(lhs):
        return rhs is None
    if lhs is None or rhs is None:
        return lhs is None and rhs is None
    lhs, rhs = _coerce_datetime_pair(lhs, rhs)
    if isinstance(lhs, bool) != isinstance(rhs, bool):
        return False
    return bool(lhs == rhs)


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0

    def current(self) -> Token:
        return self.tokens[self.pos]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def expect(self, kind: str, message: str) -> Token:
        tok = self.current()
        if tok.kind != kind:
            raise FilterSyntaxError(message, tok.pos)
        self.pos += 1
        return tok

    def parse(self) -> Predicate:
        if self.current().kind == "EOF":
            raise FilterSyntaxError("empty filter expression", 0)
        node = self.parse_or()
        if self.current().kind != "EOF":
            tok = self.current()
            raise FilterSyntaxError(f"unexpected token {tok.value!r}", tok.pos)
        return node

    def parse_or(self) -> Predicate:
        left = self.parse_and()
        while self.current().kind == "OR":
            self.advance()
            right = self.parse_and()
            prev = left
            left = lambda rec, a=prev, b=right: a(rec) or b(rec)
        return left

    def parse_and(self) -> Predicate:
        left = self.parse_not()
        while self.current().kind == "AND":
            self.advance()
            right = self.parse_not()
            prev = left
            left = lambda rec, a=prev, b=right: a(rec) and b(rec)
        return left

    def parse_not(self) -> Predicate:
        if self.current().kind == "NOT":
            self.advance()
            inner = self.parse_not()
            return lambda rec, fn=inner: not fn(rec)
        return self.parse_primary()

    def parse_primary(self) -> Predicate:
        tok = self.current()
        if tok.kind == "LPAREN":
            self.advance()
            inner = self.parse_or()
            self.expect("RPAREN", "expected closing ')'")
            return inner

        if tok.kind == "EXISTS":
            self.advance()
            field_tok = self.expect("IDENT", "expected field name after 'exists'")
            path = str(field_tok.value)
            return lambda rec, p=path: not is_missing(resolve_field(rec, p)) and resolve_field(rec, p) is not None

        if tok.kind == "MISSING":
            self.advance()
            field_tok = self.expect("IDENT", "expected field name after 'missing'")
            path = str(field_tok.value)
            return lambda rec, p=path: is_missing(resolve_field(rec, p)) or resolve_field(rec, p) is None

        if tok.kind != "IDENT":
            raise FilterSyntaxError(f"expected field name or '(', found {tok.value!r}", tok.pos)

        field_path = str(self.advance().value)
        op_tok = self.current()

        # Support `field not in [...]`
        negate_in = False
        if op_tok.kind == "NOT":
            self.advance()
            op_tok = self.expect("IN", "expected 'in' after 'not'")
            negate_in = True
        else:
            op_tok = self.advance()

        if op_tok.kind == "IN":
            items = self._parse_list_literal()
            return (
                lambda rec, p=field_path, vals=items, neg=negate_in: self._eval_in(rec, p, vals, neg)
            )

        if op_tok.kind in ("EQ", "NE", "GT", "GE", "LT", "LE"):
            rhs = self._parse_scalar_literal()
            kind = op_tok.kind
            if kind == "EQ":
                return lambda rec, p=field_path, v=rhs: _compare_equal(resolve_field(rec, p), v)
            if kind == "NE":
                return lambda rec, p=field_path, v=rhs: not _compare_equal(resolve_field(rec, p), v)
            return lambda rec, p=field_path, v=rhs, k=kind: _compare_order(resolve_field(rec, p), v, k)

        if op_tok.kind in ("REGEX", "IREGEX"):
            pattern_val = self._parse_string_or_ident()
            flags = re.IGNORECASE if op_tok.kind == "IREGEX" else 0
            try:
                compiled = re.compile(pattern_val, flags)
            except re.error as exc:
                raise FilterSyntaxError(f"invalid regex {pattern_val!r}: {exc.msg}", op_tok.pos) from exc
            return lambda rec, p=field_path, rx=compiled: self._eval_regex(rec, p, rx)

        if op_tok.kind in ("CONTAINS", "ICONTAINS", "STARTSWITH", "ENDSWITH"):
            needle = self._parse_string_or_ident()
            op_kind = op_tok.kind
            return lambda rec, p=field_path, s=needle, k=op_kind: self._eval_string_op(rec, p, s, k)

        raise FilterSyntaxError(
            f"expected comparison operator after field {field_path!r}, found {op_tok.value!r}",
            op_tok.pos,
        )

    def _parse_scalar_literal(self) -> Any:
        tok = self.current()
        if tok.kind in ("STRING", "NUMBER", "BOOL", "NULL"):
            self.advance()
            return tok.value
        if tok.kind == "IDENT":
            # Allow bare word values like level == ERROR or method == GET
            self.advance()
            return str(tok.value)
        raise FilterSyntaxError(f"expected literal value, found {tok.value!r}", tok.pos)

    def _parse_string_or_ident(self) -> str:
        tok = self.current()
        if tok.kind in ("STRING", "IDENT"):
            self.advance()
            return str(tok.value)
        raise FilterSyntaxError(f"expected string pattern, found {tok.value!r}", tok.pos)

    def _parse_list_literal(self) -> list[Any]:
        self.expect("LBRACKET", "expected '[' to start list after 'in'")
        items: list[Any] = []
        if self.current().kind == "RBRACKET":
            self.advance()
            return items
        while True:
            items.append(self._parse_scalar_literal())
            if self.current().kind == "COMMA":
                self.advance()
                continue
            break
        self.expect("RBRACKET", "expected ']' to close list")
        return items

    @staticmethod
    def _eval_in(rec: LogRecord, path: str, values: list[Any], negate: bool) -> bool:
        actual = resolve_field(rec, path)
        if is_missing(actual):
            return negate
        matched = any(_compare_equal(actual, item) for item in values)
        return not matched if negate else matched

    @staticmethod
    def _eval_regex(rec: LogRecord, path: str, compiled: re.Pattern[str]) -> bool:
        actual = resolve_field(rec, path)
        if is_missing(actual) or actual is None:
            return False
        return compiled.search(str(actual)) is not None

    @staticmethod
    def _eval_string_op(rec: LogRecord, path: str, needle: str, kind: str) -> bool:
        actual = resolve_field(rec, path)
        if is_missing(actual) or actual is None:
            return False
        haystack = str(actual)
        if kind == "CONTAINS":
            return needle in haystack
        if kind == "ICONTAINS":
            return needle.lower() in haystack.lower()
        if kind == "STARTSWITH":
            return haystack.startswith(needle)
        return haystack.endswith(needle)


def compile_filter(expr: str) -> Predicate:
    """Parse and compile a filter expression string into a LogRecord predicate."""
    tokens = tokenize(expr)
    return _Parser(tokens).parse()
