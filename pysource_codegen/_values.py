from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
from random import Random
from typing import Generic
from typing import Literal
from typing import Protocol
from typing import TypeVar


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


@dataclass(frozen=True)
class StringValues:
    nonempty: bool = False
    forbidden_characters: str = ""
    # Preserve the legacy restriction on repr() inside pre-3.12 f-strings.
    allow_escapes: bool = True

    def generate(self, rand: Random) -> str:
        alphabet = "abcxyzABCXYZ0123456789 ä{}\\\n\t'\""
        if not self.allow_escapes:
            # Sampling without quotes also keeps concatenated text escape-free.
            alphabet = alphabet.translate(str.maketrans("", "", "\\\n\t'\""))
        alphabet = "".join(c for c in alphabet if c not in self.forbidden_characters)
        if not alphabet:
            if not self.nonempty:
                return ""
            raise ValueError("No sampling characters remain")
        length = rand.randint(1 if self.nonempty else 0, 20)
        return "".join(rand.choices(alphabet, k=length))

    def accepts(self, value: object) -> bool:
        return (
            isinstance(value, str)
            and (not self.nonempty or bool(value))
            and not any(c in value for c in self.forbidden_characters)
            and (self.allow_escapes or "\\" not in repr(value))
        )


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
) -> str | int | float | bytes | bool | None:
    return rand.choice(
        [None, *text, rand.randint(0, 20), rand.uniform(0, 20), True, False]
    )


@dataclass(frozen=True)
class EscapeFreeConstants:
    """Expression constants whose repr needs no pre-PEP-701 f-string escape."""

    # A single f-string can use triple quotes around a multiline literal.
    # Nested f-strings already consume the remaining compatible quotes.
    allow_newlines: bool = False

    def generate(self, rand: Random) -> str | int | float | bytes | bool | None:
        return sample_constant(
            rand, (b"some bytes", "some text", b"", "\n" if self.allow_newlines else "")
        )

    def accepts(self, value: object) -> bool:
        if self.allow_newlines and isinstance(value, str):
            value = value.replace("\n", "")
        return not isinstance(value, (str, bytes)) or "\\" not in repr(value)


PatternKind = Literal["real", "imaginary", "number", "literal", "key"]


@dataclass(frozen=True)
class PatternValues:
    """Literal categories of Python's pattern grammar, independent of AST paths."""

    kind: PatternKind
    excluded: frozenset[object] = frozenset()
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
        if type(value) in (int, float) and isinstance(value, (int, float)):
            return (
                self.kind != "imaginary"
                and value >= 0
                and (value != 0 or math.copysign(1, value) > 0)
            )
        if type(value) is complex and isinstance(value, complex):
            return (
                self.kind != "real"
                and value.real == 0
                and value.imag >= 0
                and math.copysign(1, value.real) > 0
                and math.copysign(1, value.imag) > 0
            )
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
