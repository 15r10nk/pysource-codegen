# pysource-codegen — Agent Guide

## Project Overview

`pysource-codegen` generates random, syntactically valid Python source code.
Its primary use case is fuzz-testing tools that operate on Python source — formatters, linters, static analysers, etc.
The generated code can be compiled but should **not** be executed.

GitHub: https://github.com/15r10nk/pysource-codegen
License: MIT
Python support: 3.9 – 3.14 (CPython & PyPy)
Current version: 0.7.1

---

## Repository Layout

```
pysource_codegen/         # Main package
  __init__.py             # Public API: exports `generate`
  __main__.py             # CLI entry point (`pysource-codegen`)
  __about__.py            # Version metadata
  _codegen.py             # Top-level generate/is_valid_ast/check entry points
  _generator.py           # Core recursive AST generator (AstGenerator base class + NodeRef)
  _codegen_rules.py       # StdGenerator: shared validity rules and scope completion
  _checker.py             # AstChecker: deterministic replaying checker (used by is_valid_ast)
  _values.py              # Values protocol and context-free StringValues domains
  _scopes.py              # Shared compiler-order traversal, annotation boundaries and walrus state
  _declarations.py        # Global/nonlocal resolution at lexical scope completion
  _limits.py              # F-string nesting limits and compiler block costs
  _probe.py               # Isolated block measurements and nesting search
  _utils.py               # Helpers: ast_dump, unparse, equal_ast, walk_*, arguments …
  types.py                # Dataclasses for the three schema types
  ast_info.py             # get_info() – reads the running Python's AST schema
  py.typed                # PEP 561 marker

tests/
  test_samples.py        # One sample runner for source and AST fixtures
  _validation.py         # Shared compilation and normalized AST round-trip predicate
  _compiler.py           # Isolated compiler worker and crash recording
  find_invalid_ast.py    # Search/minimize generated AST failures
  find_valid_source.py   # Search/minimize valid source rejected by the checker
  valid_source_samples/  # Source fixtures; validity is determined per Python version
  invalid_ast_samples/   # AST-construction fixtures defining `tree = ...`

find_new_issue.py         # Script to brute-force find seeds that trigger bugs
check_source.py           # Compare the checker with Python on existing source files
minimize_crashes.py       # Replay stored crashes and reduce one input per group
run_all.py                # Run tests across multiple Python versions
```

---

## Key Abstractions

### `NodeType` / `UnionNodeType` / `BuiltinNodeType`  (`types.py`, `ast_info.py`)

`get_info()` builds and caches the schema from the running Python's `ast` class docstrings.

- **`NodeType`** — a concrete AST node.
  `fields` holds ordered `Field` objects with a name, child schema reference, optionality and
  repetition flag. `linked_fields` share a single length during traversal.

- **`UnionNodeType`** — a named choice such as `stmt` or `expr` mapping each alternative to its concrete schema.

- **`BuiltinNodeType`** — a leaf value of kind `"identifier"`, `"int"`, `"string"`, or `"constant"`.

`get_info(type_name)` resolves a string to one of these three.

### `NodeRef`  (`_generator.py`)

A lightweight wrapper that tracks the path from the tree root to any node:

```
NodeRef(parent, position, parent_attr_index)
```

Key attributes
- `position` — the parent type and field name, shared with the schema.
- `target` — during replay, the input value at this position. The checker reads it once from the parent before generating each child.
- `node` — the value under construction. `generate_field` attaches it to its parent before `context_after` runs.

The parent reference keeps list lengths in `lengths`, keyed by the first
field name of each linked group. Shared placement rules use these lengths to
identify the last child without looking ahead in an incomplete AST.

### `AstGenerator`  (`_generator.py`)

Abstract base class for generation.  Subclasses override hooks:

| Method | Purpose |
|--------|---------|
| `check_child(node, child_name, context)` | Raise `Invalid` if a contextual rule forbids this child |
| `child_allowed(node, allowed, child_name, context)` | Check static and contextual restrictions for a known candidate |
| `choose_child_type(child, info, stop, context)` | Select a concrete union member before the shared generation step |
| `defer_field(node, field, context, depth)` | Return true for fields completed later |
| `finish_generation(tree, context)` | Complete the outer scope and drain deferred bodies |
| `attr_length(node, attr, context)` | Select or reuse a length for a linked group of fields |
| `attr_length_bounds(node, attr, context)` | Minimum and maximum list lengths for an attribute |
| `allowed_placements(child, context)` | Shared allowed decisions for optional fields (`Placement.CHILD` or `Placement.NONE`) |
| `builtin_values(child, context)` | Value domain with `generate(rand)` and `accepts(value)` methods, or `None` for legacy leaf generation |
| `prepare_node(node, context)` | Initialize node state and choose linked pattern lengths |
| `context_after(context, child_context, child)` | Check completed fields and advance shared state without repairing the field |
| `use(condition=True)` | Guard restrictions so the valid-source probe can disable one reachable decision per run |
| `prepare_optional_child(child, context)` | Record an optional child decision before generating its contents |
| `choose_placement(child, context)` | Sample an allowed placement or replay the input choice |
| `choose_list_length(node, attrs, minimum, maximum)` | Sample a list length or read it from the target during replay. The shared traversal checks bounds and caches one length per linked group. |

For unions, `generate_impl` resolves the type through `choose_child_type` before
dispatching to the concrete node or builtin value. A union and its selected
type each consume a step of the growth budget. The default selector filters static restrictions, then draws candidates without
replacement until one passes `check_child`. Sampling weights live in
`_child_weights`. Rejecting a type removes all its entries from the draw.
At the growth limit, preferred terminal types are checked first. The valid-source
probe enumerates alternatives until it disables a single restriction. It reuses
the common prefix across trials and resumes normal selection after the change.
All three paths resolve walrus targets only in statements that registered them.

`generate_impl` places the selected concrete node and visits its fields.
Builtin fields go directly to `choose_builtin` for leaf selection.
For `generate_ast()`, the standard generator assigns synthetic locations as it
creates nodes. Replacement statements inherit the original location. Custom
generators can supply their own positions, so they still use
`ast.fix_missing_locations()`. Source generation and replay skip this work.

`Values` separates leaf generation from validation. The generator calls
`generate(rand)` and asserts `accepts(value)` on the result; the checker only calls
`accepts`. Domain selection resolves AST context first, keeping value classes
independent of `NodeRef` and scope state. `StringValues` handles nonempty string
parts of f-strings/templates, support for escaped format-spec braces and the existing
pre-3.12 escape policy. Its checker accepts arbitrary matching strings, not just
the sampling alphabet. Probe generation can skip a domain and use the legacy
leaf generator without running the consistency assertion. Shared node-choice
rules exclude adjacent Constant text parts before placement. On parsers requiring
a format-spec text tail, the penultimate slot is reserved for an expression so
the final text slot cannot become impossible to fill.
`EscapeFreeConstants` and `StringValues` share the pre-3.12 quote rules.
Each enclosing f-string consumes one of four delimiters. Adjacent literals
can split runs of quotes, while a format spec must fit in a single token.
At the fourth nesting level only non-string expression constants remain.
`FiniteValues` checks both type and value for MatchSingleton literals.
`PatternValues` checks a literal's category before checking whether its
effective mapping key is already in use.
Mapping patterns collect completed literal keys in a per-pattern set. The value
domain excludes collisions when selecting a direct literal, unary operand or the
last component of a complex literal. Dynamic attribute keys are left to runtime.
Capture allocation uses the chosen list lengths to locate the final subpattern.
Only mapping patterns can still bind a name afterwards via `**rest`. The checker
collects requested captures once per case. Both paths check the names actually
bound by each completed child.

Case guards are generated before patterns. Shared placement rules allow an
irrefutable pattern only in the final case (or a guarded case), and only in the
last OR alternative. Container subpatterns reset that restriction. Cases and OR
alternatives are never reordered or truncated after generation.

Leaf fields read the parent context directly unless a pattern allocates captures
or a comprehension needs a separate scope for its async flag.
`Context.copy()` uses a shallow dictionary copy. Scalar flags are local to
the child, while mutable block budgets and keyword-name sets remain shared
between siblings. Each call/class gets a fresh keyword-name set in `prepare_node`;
`context_after` registers explicit keyword names and rejects duplicates. Unpacking
keywords (`arg=None`) are excluded from this set.
Class patterns use an independent name set for `kwd_attrs` and preserve their
associated patterns. Duplicate attributes and multiple stars in sequence patterns
are rejected directly, without renaming or deleting completed children.
Each `arguments` node similarly gets a separate parameter-name set shared by
positional-only, ordinary, keyword-only, variadic and keyword variadic parameters.
Nested functions/lambdas, including those in defaults or annotations, use their
own sets. Argument lists and defaults are never shortened to repair duplicates.
Generic functions, classes and type aliases similarly own a `TypeParameterState`
shared across their type parameters. It tracks names and whether a default has
occurred. Subsequent type parameters must then generate a default too; the checker
validates the same `allowed_placements` rule. Nested generic declarations reset
this state rather than inheriting their parent's names or default ordering.

`Context.expr_context` is one of `Load`, `Store`, or `Del`. Target fields
select it once. Tuple and list elements inherit it, as does a starred store
target. The `ctx` leaf reads it directly in generation and replay.

For unpacking targets, `_check_starred` checks the already placed direct
elements of the current list/tuple. A second starred target is forbidden without
deleting any elements. Nested sequences are independent; expression unpacking
can still contain multiple starred elements. The checker uses the same rule
while rebuilding the target tree.

Format-spec limits count nested replacement fields, not literal/empty specs.
Each nested f-string/template literal starts its own count. A runtime parser
probe detects versions requiring trailing text after a format-spec replacement
field, including an empty trailing Constant on early Python 3.12. Shared value
and placement rules preserve this canonical parser shape.

Generated template interpolations normally use `str=None`. CPython needs
explicit text for annotations it stringifies. Scope completion supplies that
text after resolving walrus targets. Replayed interpolations may retain explicit
text, which `context_after` checks against the expression, conversion and format
spec. The project's decompiler supports `str=None` even on Python 3.14.0, unlike
that version's standard-library unparser (CPython #138774).

Try nodes generate `finalbody` before `handlers`. Shared list bounds require
handlers when finally is empty and forbid `else` without handlers. A bare handler
is allowed only at the last planned position; `except*` always requires a type.
When compiler limits rule out handlers, ordinary try nodes must select finally.

`CompilerOrderVisitor` centralizes expression-scope traversal. Lambda defaults
and the first comprehension iterable are visited outside their body scope;
targets, filters and results follow compiler order (dict value before key).
Function and class bodies are queued on the enclosing lexical scope. Once that
scope is complete, declaration resolution exposes its bindings and starts the
queued bodies. `DeferredScope.bound` tracks closure bindings separately from
`type_params`, which blocks those names for `nonlocal`. A class attribute can
shadow a type parameter without adding a closure binding. Generic classes
implicitly assign `__type_params__` before the first statement.

Walrus targets in comprehensions keep their identifier choice
pending until the iteration targets are known. The compiler-order walk completes
those names or validates the replayed choice before resolving declarations. An
iteration name may be reused by multiple for-clauses. Global walrus assignments
can require cleanup blocks even for empty iteration targets. Generation reserves
space when a function has pending globals. Replay knows the declared names and
charges only the affected assignments.
Before Python 3.11 an eager nested async comprehension requires a direct
suspension in its enclosing comprehension. Replay checks that requirement
after all clauses have been visited.
Function bodies share one FunctionState across shallow context copies. The return
choice is recorded before its expression, and yield/await choices use the same
state to exclude invalid asynchronous generator returns. Annotation
restrictions are selected before generating children: generic function
annotations and generic class bases/keywords enter a type scope. Nested lambda
bodies reset it, while comprehension walruses retain the enclosing type-scope
restriction. Annotations are never rewritten to remove expressions.

Import aliases choose `asname` before `name`, so the reserved-name check knows
which name the import binds. Relative import levels use a shared predicate,
not a finite choice restriction: valid levels above the random sampling range
remain accepted by the checker. Lazy-import flags are chosen after the other
import fields and restricted through `builtin_values`.

### `StdGenerator`  (`_codegen_rules.py`)

The production subclass.  Contains all the rules that make the generated code compilable:
- `check_child` — encodes ~500 lines of AST grammar constraints (scope, f-strings, delete targets, comprehension restrictions, match statements, …).
- `allowed_placements`, `builtin_values`, `check_child` — select and check
  local field constraints, including expression contexts and conversion flags.
- `_finish_scope` — resolves pending walrus names and declarations, then drains
  deferred bodies.
- `NodeType.linked_fields` — enforces same-length pairs for `Compare`, `Dict`, `MatchClass`, `MatchMapping`, `arguments`.

### `AstChecker`  (`_checker.py`)

A deterministic checker built on top of `StdGenerator`.  Given an existing `tree`, it "generates" by always choosing the same node as the target tree, then checks that the result equals the target.  This verifies that the tree satisfies all `StdGenerator` rules without randomness:

- `choose_child_type` checks the target type against the union and `child_allowed`, raising `Invalid` if either check fails.
- `choose_list_length` checks that every field in a group is a list of the same length before replaying its children.
- `choose_placement` checks whether the target field is actually `None` and validates that decision against the shared `allowed_placements` rules.
- `_choose_match_names` reads capture allocations from the target; the inherited `_split_required_match_names` validates them using the same bounds as random generation.
- `choose_builtin` checks the builtin type and any shared
  `builtin_values` restrictions before copying the leaf value
  from the target.
- Invalid trees (wrong lengths, missing attributes, etc.) surface as `Invalid`, `AttributeError`, or `IndexError` → `check()` returns `False`.

### `is_valid_ast`  (`_codegen.py`)

Delegates to `AstChecker.check`. The independent test oracle is `tests._validation.is_valid_python`.

---

## Test Infrastructure

### Running tests

```bash
# Standard run (uses the project venv / hatch)
hatch run test

# Specific Python version
uvx -p 3.9 python -m unittest
uvx -p 3.15 python -m unittest

# Type checking (all supported versions)
hatch run types:check
```

### Sample-based tests

All regression tests use standalone source or AST samples. Do not add fixed-seed,
mock-based, or implementation-specific regression tests. Preserve edge cases as
samples instead.

`TestSamples` loads both directories and compares
`is_valid_ast(tree) == is_valid_python(tree)` when Python gives a verdict.
CPython defines the reference for each Python version. On PyPy, use the
verified CPython verdicts in `tests/_pypy.py` for known sample differences.
Check new differences against matching CPython before recording them.
Keep interpreter bugs out of the generation rules.

On PyPy, `find_new_issue.py` and `check_source.py` save minimized candidates
under `pypy_issues/<python_version>/<kind>_samples/` by default. These are
unverified findings. Review each fixture before copying it to the matching
`tests/` directory and rerunning the sample with the corresponding CPython.
A checker mismatch there still needs investigation in the project.
Directory names describe the sample's origin. The same sample may be valid
on one Python version and invalid on another.

`is_valid_python` requires the original AST and its generated source to compile,
and a normalized `unparse`/`parse` round-trip to preserve the AST. Only type ignores
and template text are normalized. String and bytes values must match exactly.
The parser round-trip enforces structural constraints. From Python 3.14,
the validator also checks unevaluated annotations on non-simple assignments
in an evaluated position. Only statement containers need to be traversed
to find those assignments.
Represented Python programs are never executed. AST fixtures are evaluated only
to construct their trees.

Each test or search process reuses an isolated compiler worker. A compiler
`SystemError`, assertion failure or fatal signal gives no validity verdict
(`None`). Skip the sample in tests and ignore it during search and minimization.
Keep ordinary syntax errors and static block limits in the validity rules.
Compiler crashes are saved under `crashes/<python_version>/<sha256>.py`.
Source failures store the source for compilation only. AST failures store a
script that reconstructs and compiles the original tree. PyPy directories use
a `pypy-` prefix to distinguish builds with the same Python version.

Run `uv run -p 3.14 minimize_crashes.py` with the affected interpreter to replay
its saved failures. Pass a directory to check the same inputs on another build.
The tool groups failures by phase and normalized error or exit status. It shrinks
the smallest example in each group and verifies that the result still fails.
The originals remain untouched. `minimized/<replay_version>/index.json` maps
each representative to its inputs, includes native diagnostics for the first
input and lists cases that no longer reproduce.
A shared signal alone does not establish a common cause.

Source syntax and AST node classes unavailable on a Python version are reported
as explicit skips because there is no tree to replay. Missing required AST fields
are checked as invalid inputs, not silently skipped.

The two search/minimization paths share this predicate. Generator/checker
mismatches are reported as findings; minimization preserves both the Python
validity and checker result.

### find_new_issue

``` bash
uv run -p 3.15 find_new_issue.py --num-seeds 20
```

can be used to find with fuzzing new issues in pysource-codegen itself.
new issues should be fixed in one commit.
problems with the unparsing should be fixed in vendor/ast_decompiler (with a test-case and seperate commit)

## Adding / Changing Rules

1. **Grammar constraints** go in `StdGenerator.check_child` (`_codegen_rules.py`). Register child-specific rules in `_child_checks`, just like node setup in `_preparations`. Raise `Invalid` to forbid a child. Returning normally allows it.

2. **Local field constraints** use `allowed_placements`, `builtin_values`, or
   `check_child`: generation selects permitted values and the checker checks
   those same rules. Use `context_after` to validate completed fields and update
   shared state.

3. **Lexical-scope completion** runs in `StdGenerator._finish_scope`. Keep local
   constraints in the shared field and node rules.

4. **List-length constraints** go in `StdGenerator.attr_length_bounds` and `ast_info._linked_list_fields`. Use `choose_list_length` for sampling decisions that do not restrict replay.

5. **New AST node types** are discovered from the running interpreter. Add
   grammar or placement rules where the AST schema alone is insufficient.

6. **Pattern captures** use shared allocation bounds and post-placement checks in `StdGenerator`. Override selection hooks in `AstChecker`, not the validation rules. Duplicate captures, inconsistent OR alternatives, and unfulfilled capture budgets raise `Invalid` in both paths.

---

## Common Pitfalls

- Use `NodeRef(node_ref, field.position, index)` to give `generate_impl` the child's path before its value has been selected.

- **Enumerate order** — `for i, e in enumerate(value)` (not `e, i`).

- **`AstChecker.rand`** — always raises `AssertionError`.  Any code path that calls `self.rand` in `AstChecker` is a bug.  Use `choose_placement` or override the relevant `generate_*` method.

---

## CI / Tooling

- **Hatch** — build, test, and type-check environments.
- **mypy** — strict type checking across all supported Python versions via `hatch run types:check`.
- **commitizen** — conventional commits and changelog generation.
- **cogapp** — inline code generation in `*.md` files (`hatch run cog:update`).

---

## Agent Rules

- **Always run `uv run run_all.py` before committing.** This runs the test suite across all supported Python versions (3.9 – 3.15) and must be fully green before any commit.
