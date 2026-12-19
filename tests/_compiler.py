"""Compile samples in a reusable interpreter. Never execute the sample."""

from __future__ import annotations

import ast
import atexit
import copyreg
import hashlib
import io
import os
import pickle
import signal
import subprocess
import sys
import warnings
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import BinaryIO
from typing import Callable

CRASHES = Path(__file__).resolve().parents[1] / "crashes"


def crash_directory() -> Path:
    version = sys.version.split()[0]
    if sys.implementation.name != "cpython":
        version = f"{sys.implementation.name}-{version}"
    return CRASHES / version


def _serve() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except ImportError:
        pass
    warnings.simplefilter("ignore", SyntaxWarning)
    warnings.simplefilter("ignore", DeprecationWarning)
    print("ready", flush=True)
    while True:
        try:
            source, tree, parse_only = pickle.load(sys.stdin.buffer)
        except EOFError:
            return

        # The last marker tells the parent which input to save even on SIGABRT.
        if hasattr(signal, "alarm"):
            signal.alarm(10)
        try:
            if parse_only:
                ast.parse(source)
            else:
                compile(source, "<source>", "exec", dont_inherit=True)
            if tree is not None:
                print("ast", flush=True)
                # Parsed and generated trees already carry locations. Only
                # hand-built fixtures and reduced candidates may need them.
                try:
                    compile(tree, "<ast>", "exec", dont_inherit=True)
                except TypeError:
                    compile(
                        ast.fix_missing_locations(tree),
                        "<ast>",
                        "exec",
                        dont_inherit=True,
                    )
        except (SystemError, AssertionError) as error:
            print("crash", ascii(error), flush=True)
            return
        except Exception as error:
            print("invalid", ascii(error), flush=True)
        else:
            print("valid", flush=True)
        finally:
            if hasattr(signal, "alarm"):
                signal.alarm(0)


class _Worker:
    def __init__(self) -> None:
        from tempfile import TemporaryFile

        self.owner = os.getpid()
        # A native traceback can fill a pipe before the worker exits. Read
        # diagnostics only on failure, without flooding the progress display.
        self.diagnostics: BinaryIO = TemporaryFile()
        self.process = subprocess.Popen(
            [sys.executable, "-IS", __file__],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.diagnostics,
        )
        assert self.process.stdout is not None
        if self.process.stdout.readline().strip() != b"ready":
            message = self.close()
            raise RuntimeError(f"Could not start compiler worker: {message}")

    def close(self) -> str:
        with self.diagnostics, self.process:
            self.process.kill()
            self.process.wait()
            self.diagnostics.seek(0)
            return self.diagnostics.read().decode("utf-8", errors="replace")


_worker: _Worker | None = None


@atexit.register
def _close() -> str:
    global _worker
    if _worker is None or _worker.owner != os.getpid():
        return ""
    worker, _worker = _worker, None
    return worker.close()


def _compiler() -> subprocess.Popen[bytes]:
    global _worker
    if (
        _worker is None
        or _worker.owner != os.getpid()
        or _worker.process.poll() is not None
    ):
        _worker = _Worker()
    return _worker.process


AST_PREFIX = "from ast import *\nfrom math import inf, nan\n\ntree = "
AST_SUFFIX = (
    "\ncompile(fix_missing_locations(tree), '<ast>', 'exec', dont_inherit=True)\n"
)


def ast_reproducer(tree: ast.Module) -> str:
    # Re-parsing source loses fields such as Interpolation.str=None.
    return AST_PREFIX + ast.dump(tree, include_attributes=True, indent=2) + AST_SUFFIX


def save_crash(source: str, directory: Path) -> Path:
    data = source.encode("utf-8")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (hashlib.sha256(data).hexdigest() + ".py")
    try:
        with path.open("xb") as file:
            file.write(data)
    except FileExistsError:
        pass
    return path


class _TreePickler(pickle.Pickler):
    # Reconstruct fields directly. Some 3.15 AST constructors reject pickled
    # nodes with implicit defaults (e.g. keyword.arg for **kwargs).
    def reducer_override(self, obj: object):
        if isinstance(obj, ast.AST):
            # NEWOBJ allocates the node directly, without calling __init__.
            return copyreg.__newobj__, (type(obj),), vars(obj)  # type: ignore[attr-defined]
        return NotImplemented


@dataclass(frozen=True)
class Failure:
    phase: str
    error: str
    crash: bool
    diagnostics: str = field(default="", compare=False, repr=False)


def compile_failure(
    source: str, tree: ast.Module | None = None, *, parse_only: bool = False
) -> Failure | None:
    """Run in isolation without recording intermediate minimization candidates."""
    data = io.BytesIO()
    _TreePickler(data, protocol=pickle.HIGHEST_PROTOCOL).dump(
        (source, tree, parse_only)
    )
    worker = _compiler()
    assert worker.stdin is not None and worker.stdout is not None
    phase = "parse" if parse_only else "source"
    try:
        worker.stdin.write(data.getbuffer())
        worker.stdin.flush()
        reply = worker.stdout.readline().strip()
        if reply == b"ast":
            phase = "ast"
            reply = worker.stdout.readline().strip()
    except BrokenPipeError:
        reply = b""
    if reply == b"valid":
        return None
    if reply.startswith(b"invalid "):
        return Failure(phase, reply[8:].decode("ascii"), False)

    if reply.startswith(b"crash "):
        error = reply[6:].decode("ascii")
    elif not reply and worker.wait() not in (0, 1):
        error = f"exit status {worker.returncode}"
    else:
        diagnostics = _close()
        raise RuntimeError(
            f"Unexpected compiler worker response: {reply!r} {diagnostics}"
        )
    return Failure(phase, error, True, _close())


class ParserCrash(SyntaxError):
    """No AST is available for this input."""


def parse_source(source: str, filename: str = "<unknown>") -> ast.Module:
    # On PyPy 3.9 even ast.parse("del [],0") can segfault. Only parse
    # inputs in this process after the worker has parsed them successfully.
    if sys.implementation.name == "pypy" and sys.version_info[:2] == (3, 9):
        failure = compile_failure(source, parse_only=True)
        if failure is not None:
            if failure.crash:
                path = save_crash(source, crash_directory())
                raise ParserCrash(f"{failure.error}, saved to {path}")
            raise SyntaxError(failure.error)
    try:
        return ast.parse(source, filename=filename)
    except ValueError as error:
        # CPython 3.12.0–3.12.4 raises ValueError for f"{0:{x=}}".
        # Like a syntax error, this leaves no AST for the checker to replay.
        raise SyntaxError(str(error)) from error


def _compile_python(
    source: str, tree: ast.Module, add_detail: Callable[..., None]
) -> bool | None:
    """Return None when the compiler cannot give a validity verdict."""
    failure = compile_failure(source, tree)
    if failure is None:
        return True
    if not failure.crash:
        add_detail(failure.phase, failure.error)
        return False
    if failure.phase == "ast":
        source = ast_reproducer(tree)
    path = save_crash(source, crash_directory())
    add_detail("Compiler crash:", failure.error, path)
    return None


if __name__ == "__main__":
    _serve()
