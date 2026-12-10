from __future__ import annotations

from dataclasses import dataclass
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
