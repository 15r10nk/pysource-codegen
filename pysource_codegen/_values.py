from __future__ import annotations

from collections.abc import Container
from dataclasses import dataclass
from functools import lru_cache
import math
from random import Random
from typing import Generic
from typing import Literal
from typing import Protocol
from typing import TypeVar

from .types import ConstantValue


T = TypeVar("T", covariant=True)


@lru_cache
def identifier_pool(extra: int = 0) -> tuple[str, ...]:
    """Names used for sampling. Replay accepts arbitrary valid identifiers."""
    return tuple(f"name_{i}" for i in range(6 + extra))


def available_identifiers(excluded: set[str]) -> list[str]:
    """Leave at least six candidates even if every excluded name is in the pool."""
    return [name for name in identifier_pool(len(excluded)) if name not in excluded]


class Values(Protocol[T]):
    def generate(self, rand: Random) -> T: ...

    def accepts(self, value: object) -> bool: ...


# Structural conformance avoids Protocol/dataclass __init__ issues on Python 3.9.7.
@dataclass(frozen=True)
class FiniteValues(Generic[T]):
    choices: tuple[T, ...]

    def generate(self, rand: Random) -> T:
        return rand.choice(self.choices)

    def accepts(self, value: object) -> bool:
        for choice in self.choices:
            if type(value) is type(choice) and value == choice:
                return True
        return False


def encodable_as_utf8(text: str) -> bool:
    """Surrogate code points require an escape in Python source."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _escape_free(text: str) -> bool:
    # Before PEP 701, replacement fields cannot contain backslashes.
    # Tabs can appear literally, but NUL and carriage returns need escapes.
    return (
        "\\" not in text
        and "\0" not in text
        and "\r" not in text
        and encodable_as_utf8(text)
    )


@dataclass(frozen=True)
class StringValues:
    nonempty: bool = False
    nested_format_spec: bool = False
    allow_escapes: bool = True

    def generate(self, rand: Random) -> str:
        alphabet = "abcxyzABCXYZ0123456789 ä"
        if not self.nested_format_spec:
            alphabet += "{}"
        if self.allow_escapes:
            # Quotes can require escaping in concatenated text, too.
            alphabet += "\\\n\t'\""
        else:
            alphabet += "\t"
        length = rand.randint(1 if self.nonempty else 0, 20)
        return "".join(rand.choices(alphabet, k=length))

    def accepts(self, value: object) -> bool:
        if not isinstance(value, str) or (self.nonempty and not value):
            return False
        if not self.allow_escapes and not _escape_free(value):
            return False
        if self.nested_format_spec:
            # Adjacent literals can split quote runs, but a format spec
            # has to fit inside one token without escaping braces.
            return (
                "{" not in value and "}" not in value
                and ("'''" not in value or '"""' not in value)
            )
        return True


_CONSTANT_TEXT = (
    b"some bytes",
    "some const text",
    b"",
    "",
    "'\"'''\"\"\"{}\\",
    b"'\"'''\"\"\"{}\\",
    b"\xef\xbb\xbf",  # utf-8
    b"\xff\xfe\0\0",  # utf-32
    b"\0\0\xfe\xff",  # utf-32be
    b"\xff\xfe",  # utf-16
    b"\xfe\xff",  # utf-16be
)


def sample_constant(
    rand: Random, text: tuple[str | bytes, ...] = _CONSTANT_TEXT
) -> ConstantValue:
    value = rand.choice((*text, None, True, False, Ellipsis, int, float, complex))
    if not isinstance(value, type):
        return value
    if value is float:
        return rand.uniform(0, 20)
    number = rand.randint(0, 20)
    return number if value is int else number * 1j


@dataclass(frozen=True)
class EscapeFreeConstants:
    """Constants inside pre-PEP-701 replacement fields."""

    # A single f-string can use triple quotes around a multiline literal.
    # Nested f-strings already consume the remaining compatible quotes.
    allow_newlines: bool = False

    def generate(self, rand: Random) -> ConstantValue:
        newline = "\n" if self.allow_newlines else ""
        return sample_constant(
            rand, (b"some bytes", "some text", b"", newline, "\t", b"\t")
        )

    def accepts(self, value: object) -> bool:
        if isinstance(value, bytes):
            if not value.isascii():
                return False
            value = value.decode("ascii")
        if isinstance(value, str):
            return _escape_free(value) and (self.allow_newlines or "\n" not in value)
        return True


def is_literal_constant(value: object) -> bool:
    """Values that parse back into a single Constant node."""
    if type(value) is int:
        return value >= 0
    if type(value) is float:
        return value >= 0 and math.copysign(1, value) > 0
    if type(value) is complex:
        return (
            value.real == 0
            and value.imag >= 0
            and math.copysign(1, value.real) > 0
            and math.copysign(1, value.imag) > 0
        )
    return value is None or value is Ellipsis or type(value) in (str, bytes, bool)


PatternKind = Literal["real", "imaginary", "number", "literal", "key"]


@dataclass(frozen=True)
class PatternValues:
    """Literal categories of Python's pattern grammar, independent of AST paths."""

    kind: PatternKind
    excluded: Container[object] = ()
    offset: int | float | complex = 0
    sign: int = 1

    def generate(self, rand: Random) -> str | int | float | complex | bytes | bool | None:
        candidates = [
            None,
            True,
            False,
            "some const text",
            b"some bytes",
            rand.randint(0, 20),
            rand.uniform(0, 20),
            rand.randint(0, 20) * 1j,
        ]
        allowed = [value for value in candidates if self.accepts(value)]
        if allowed:
            return rand.choice(allowed)
        # A long mapping may exhaust the sampling pool. Numeric literals still
        # provide an unbounded choice, including the imaginary part of a BinOp.
        value: int | complex = 0j if self.kind == "imaginary" else 0
        step = 1j if self.kind == "imaginary" else 1
        while not self.accepts(value):
            value += step
        return value

    def _accepts_literal(self, value: object) -> bool:
        if type(value) in (int, float):
            return self.kind != "imaginary" and is_literal_constant(value)
        if type(value) is complex:
            return self.kind != "real" and is_literal_constant(value)
        if value is None or type(value) is bool:
            return self.kind == "key"
        return self.kind in ("literal", "key") and type(value) in (str, bytes)

    def accepts(self, value: object) -> bool:
        if not self._accepts_literal(value):
            return False
        key = (
            self.offset + self.sign * value
            if isinstance(value, (int, float, complex))
            else value
        )
        return key not in self.excluded
