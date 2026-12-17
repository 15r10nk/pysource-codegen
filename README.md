[![pypi version](https://img.shields.io/pypi/v/pysource-codegen.svg)](https://pypi.org/project/pysource-codegen/)
![Python Versions](https://img.shields.io/pypi/pyversions/pysource-codegen)
![PyPI - Downloads](https://img.shields.io/pypi/dw/pysource-codegen)
[![GitHub Sponsors](https://img.shields.io/github/sponsors/15r10nk)](https://github.com/sponsors/15r10nk)

# Introduction


`pysource_codegen` is able to generate random python code which can be compiled.
The compiled code should not be executed.

This is still a very early version, but it does its job.
It is general useful to test tools like formatters, linters or anything which operates on python code.

## Install:
``` bash
pip install pysource-codegen
```

For a standalone checkout of this branch, install the same decompiler revision
as the test and benchmark suites. It supports template strings and preserves
literal braces in format specifications. The Playground workspace uses its
local checkout.

```bash
pip install -e . "ast-decompiler @ git+https://github.com/15r10nk/ast_decompiler.git@afc707f6a46e50e85a51aafdf4cb8394f5417735"
```

## Usage:

The tool can be used over the CLI:

``` bash
pysource-codegen --seed 42
```

or as a library:

```python
from pysource_codegen import generate

seed = 42
print(generate(seed))
```

You might find [pysource-minimize](https://github.com/15r10nk/pysource-minimize) also useful
to reduce the generated code which triggers your bug down to a minimal code snipped,
which can be used to fix the issue.

```python
from pysource_codegen import generate
from pysource_minimize import minimize


def contains_bug(code):
    """
    returns True if the code triggers a bug and False otherwise
    """
    try:
        test_something_with(code)  # might throw

        if "bug" in code:  # maybe other checks
            return True
    except:
        return True
    return False


def find_issue():
    for seed in range(0, 10000):
        code = generate(seed)

        if contains_bug(code):
            new_code = minimize(code, contains_bug)

            print("the following code triggers a bug")
            print(new_code)

            return


find_issue()
```


## Check existing source

Scan files or directories for disagreements between Python validation and the
generator's checker: valid code rejected by the checker, or invalid code it accepts.

```bash
uv run -p 3.15 check_source.py path/to/project another_file.py
```

The first finding is minimized and saved in `tests/valid_source_samples/`.
Use `--all` to continue scanning after a finding, or `--output DIRECTORY` to
save samples elsewhere. Run with the Python version you want to check. Validity
uses the shared compilation and AST round-trip checks. Minimization preserves
both the Python validity and the checker result. Source that cannot be parsed
has no AST to check and is skipped. Source is never executed.

Checks run in parallel using the available CPUs; use `--workers N` to limit them.
Rich shows file progress, active workers, cache hits, findings and minimization
progress. Completed checks are stored incrementally in a SQLite content-hash
cache, so unchanged and duplicate files are skipped on subsequent runs. The
cache is invalidated when the interpreter or validation tools change. Use
`--cache FILE` for a different cache location or `--no-cache` to force a fresh scan.


## Benchmarks

The ASV suite measures AST generation, source generation, and AST checking on
seeds 0 through 44 with the default limits and with `node_limit=1000`. It times
the checker on ASTs prepared in setup. ASV uses CPython 3.15.3 and the same pinned
decompiler revision for every commit so the benchmarks run outside the Playground
workspace. The pinned revision supports nested f-strings in both limit profiles.

```bash
uvx --from asv==0.6.6 asv check
uvx --from asv==0.6.6 asv continuous 47d6fdf HEAD
```

Replace `47d6fdf` with the commit you want to use as the baseline. ASV stores
local results under `.asv/results/`.

## Bugs found in other projects:

### black

* https://github.com/psf/black/issues/3676
* https://github.com/psf/black/issues/3678
* https://github.com/psf/black/issues/3677

### cpython

#### 3.12
* https://github.com/python/cpython/issues/109219
* https://github.com/python/cpython/issues/109823
* https://github.com/python/cpython/issues/109719
* https://github.com/python/cpython/issues/109627
* https://github.com/python/cpython/issues/109219
* https://github.com/python/cpython/issues/109118
* https://github.com/python/cpython/issues/109114
* https://github.com/python/cpython/issues/109889

#### 3.13
* https://github.com/python/cpython/issues/120367
* https://github.com/python/cpython/issues/120225
* https://github.com/python/cpython/issues/124746
* https://github.com/python/cpython/issues/124871

#### 3.14

* https://github.com/python/cpython/issues/138558
* https://github.com/python/cpython/issues/138479
* https://github.com/python/cpython/issues/138349
* https://github.com/python/cpython/issues/132479

<!--[[[cog
import requests,cog

url = "https://raw.githubusercontent.com/15r10nk/sponsors/refs/heads/main/sponsors_readme.md"
response = requests.get(url)
response.raise_for_status()  # Raise an exception for bad status codes
cog.out(response.text)
]]]-->
## Sponsors

I would like to thank my sponsors. Without them, I would not be able to invest so much time in my projects.

### Gold sponsor 🥇

<p align="center">
  <a href="https://pydantic.dev/logfire">
    <picture>
      <img src="https://pydantic.dev/assets/for-external/pydantic_logfire_logo_endorsed_lithium_rgb.svg" alt="logfire" width="300"/>
    </picture>
  </a>
</p>

### Bronze sponsor 🥉

<p align="center">
  <a href="https://openai.com">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/15r10nk/sponsors/refs/heads/main/logos/OAI_OpenAI_Wordmark_White.svg">
      <img src="https://raw.githubusercontent.com/15r10nk/sponsors/refs/heads/main/logos/OAI_OpenAI_Wordmark_Black.svg" alt="openai" width="300"/>
    </picture>
  </a>
</p>

<!--[[[end]]]-->


## Todo:

* [ ] refactor the existing code
  * add better context information to `probability()`
  * remove `fix()` function and move code into `probability()`
* [ ] use probabilities for the ast-nodes from existing python code (use markov chains)
* [x] support older python versions
* [ ] allow to customize the probabilities to generate code to test specific language features
* [ ] [hypothesis](https://hypothesis.readthedocs.io/en/latest/) support
