from __future__ import annotations

from dataclasses import dataclass
import math
from random import Random
from typing import Protocol
from typing import TypeVar


T = TypeVar("T", covariant=True)


class Values(Protocol[T]):
    def generate(self, rand: Random) -> T: ...

    def accepts(self, value: object) -> bool: ...


# Structural conformance avoids Protocol/dataclass __init__ issues on Python 3.9.7.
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


@dataclass(frozen=True)
class EscapeFreeConstants:
    """Expression constants whose repr needs no pre-PEP-701 f-string escape."""

    # A single f-string can use triple quotes around a multiline literal.
    # Nested f-strings already consume the remaining compatible quotes.
    allow_newlines: bool = False

    def generate(self, rand: Random) -> str | int | float | bytes | bool | None:
        return rand.choice(
            [
                None,
                b"some bytes",
                "some text",
                b"",
                "\n" if self.allow_newlines else "",
                rand.randint(0, 20),
                rand.uniform(0, 20),
                True,
                False,
            ]
        )

    def accepts(self, value: object) -> bool:
        if self.allow_newlines and isinstance(value, str):
            value = value.replace("\n", "")
        return not isinstance(value, (str, bytes)) or "\\" not in repr(value)


@dataclass(frozen=True)
class PatternValues:
    """Literal categories of Python's pattern grammar, independent of AST paths."""

    kind: str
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
        assert self.kind != "singleton"
        value: int | complex = 0j if self.kind == "imaginary" else 0
        step = 1j if self.kind == "imaginary" else 1
        while not self.accepts(value):
            value += step
        return value

    def accepts(self, value: object) -> bool:
        singleton = value is None or type(value) is bool
        if self.kind == "singleton":
            return singleton
        real = (
            type(value) in (int, float)
            and isinstance(value, (int, float))
            and value >= 0
            and (value != 0 or math.copysign(1, value) > 0)
        )
        imaginary = (
            type(value) is complex
            and isinstance(value, complex)
            and value.real == 0
            and value.imag >= 0
            and math.copysign(1, value.real) > 0
            and math.copysign(1, value.imag) > 0
        )
        if self.kind == "real":
            allowed = real
        elif self.kind == "imaginary":
            allowed = imaginary
        elif self.kind == "number":
            allowed = real or imaginary
        else:
            allowed = (
                real or imaginary or type(value) in (str, bytes)
                or (self.kind == "key" and singleton)
            )
        if not allowed:
            return False
        key = (
            self.offset + self.sign * value
            if isinstance(value, (int, float, complex))
            else value
        )
        return key not in self.excluded
