"""Compile samples in a reusable interpreter. Never execute the sample."""

from __future__ import annotations

import ast
import atexit
import hashlib
import io
import os
from pathlib import Path
import pickle
import signal
import subprocess
import sys
import warnings
from typing import Callable

CRASHES = Path(__file__).resolve().parents[1] / "crashes"


def _serve() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except ImportError:
        pass
    warnings.simplefilter("ignore", SyntaxWarning)
    print("ready", flush=True)
    while True:
        try:
            source, tree = pickle.load(sys.stdin.buffer)
        except EOFError:
            return

        # The last marker tells the parent which input to save even on SIGABRT.
        if hasattr(signal, "alarm"):
            signal.alarm(10)
        try:
            compile(source, "<source>", "exec", dont_inherit=True)
            print("ast", flush=True)
            compile(ast.fix_missing_locations(tree), "<ast>", "exec", dont_inherit=True)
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


_worker: subprocess.Popen[bytes] | None = None
_owner = 0


@atexit.register
def _close() -> None:
    global _worker
    if _worker is not None and _owner == os.getpid():
        with _worker:
            _worker.kill()
        _worker = None


def _compiler() -> subprocess.Popen[bytes]:
    global _worker, _owner
    if _worker is None or _owner != os.getpid() or _worker.poll() is not None:
        _owner = os.getpid()
        _worker = subprocess.Popen(
            [sys.executable, "-IS", __file__],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        assert _worker.stdout is not None
        if _worker.stdout.readline().strip() != b"ready":
            _close()
            raise RuntimeError("Could not start compiler worker")
    return _worker


def _save_crash(source: str, tree: ast.Module | None) -> Path:
    if tree is not None:
        # Re-parsing source loses fields such as Interpolation.str=None.
        source = (
            "from ast import *\nfrom math import inf, nan\n\n"
            f"tree = {ast.dump(tree, include_attributes=True, indent=2)}\n"
            "compile(fix_missing_locations(tree), '<ast>', 'exec', dont_inherit=True)\n"
        )
    data = source.encode("utf-8")
    directory = CRASHES / sys.version.split()[0]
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
            return ast.AST.__new__, (type(obj),), vars(obj)
        return NotImplemented


def _compile_python(
    source: str, tree: ast.Module, add_detail: Callable[..., None]
) -> bool | None:
    """Return None when the compiler cannot give a validity verdict."""
    data = io.BytesIO()
    _TreePickler(data, protocol=pickle.HIGHEST_PROTOCOL).dump((source, tree))
    worker = _compiler()
    assert worker.stdin is not None and worker.stdout is not None
    ast_phase = False
    try:
        worker.stdin.write(data.getbuffer())
        worker.stdin.flush()
        reply = worker.stdout.readline().strip()
        if reply == b"ast":
            ast_phase = True
            reply = worker.stdout.readline().strip()
    except BrokenPipeError:
        reply = b""
    if reply == b"valid":
        return True
    if reply.startswith(b"invalid "):
        add_detail(reply.decode("ascii"))
        return False

    if reply.startswith(b"crash "):
        error = reply[6:].decode("ascii")
    elif not reply and worker.wait() not in (0, 1):
        error = f"exit status {worker.returncode}"
    else:
        _close()
        raise RuntimeError(f"Unexpected compiler worker response: {reply!r}")
    _close()
    path = _save_crash(source, tree if ast_phase else None)
    add_detail("Compiler crash:", error, path)
    return None


if __name__ == "__main__":
    _serve()
