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
  _codegen_rules.py       # StdGenerator: all validity rules / probability_try / fix
  _checker.py             # AstChecker: deterministic replaying checker (used by is_valid_ast)
  _values.py              # Values protocol and context-free StringValues domains
  _scopes.py              # Shared compiler-order traversal, annotation boundaries and walrus state
  _declarations.py        # Global/nonlocal resolution at lexical scope completion
  _limits.py              # Runtime detection of f-string nesting limits
  _utils.py               # Helpers: ast_dump, unparse, equal_ast, walk_*, arguments …
  static_type_info.py     # Hand-written AST schema (NodeType / UnionNodeType / BuiltinNodeType)
  types.py                # Dataclasses for the three schema types
  ast_info.py             # get_info() – looks up static_type_info at runtime
  py.typed                # PEP 561 marker
  rules/
    rules_base.py         # RulesBase abstract base class
    legacy.py             # Placeholder Rules subclass

tests/
  test_samples.py        # One sample runner for source and AST fixtures
  _validation.py         # Shared compilation and normalized AST round-trip predicate
  find_invalid_ast.py    # Search/minimize generated AST failures
  find_valid_source.py   # Search/minimize valid source rejected by the checker
  valid_source_samples/  # Source fixtures; validity is determined per Python version
  invalid_ast_samples/   # AST-construction fixtures defining `tree = ...`

find_new_issue.py         # Script to brute-force find seeds that trigger bugs
run_all.py                # Run tests across multiple Python versions
```

---

## Key Abstractions

### `NodeType` / `UnionNodeType` / `BuiltinNodeType`  (`types.py`, `static_type_info.py`)

The AST grammar is encoded as a hand-written dictionary in `static_type_info.py`.

- **`NodeType`** — a concrete AST node.
  `fields` maps `attr_name → (child_type_name, quantity)` where quantity is:
  - `""` — exactly one child
  - `"?"` — optional (may be `None`)
  - `"*"` — a list of zero or more children

- **`UnionNodeType`** — a named choice between several node type names (e.g. `"stmt"`, `"expr"`, `"_deleteTargets"`).

- **`BuiltinNodeType`** — a leaf value of kind `"identifier"`, `"int"`, `"string"`, or `"constant"`.

`get_info(type_name)` resolves a string to one of these three.

### `NodeRef`  (`_generator.py`)

A lightweight wrapper that tracks the path from the tree root to any node:

```
NodeRef(parent, parent_attr, parent_attr_index, node)
```

Key methods:
- `all_parents()` → `list[tuple[str, str]]` — the ancestor chain as `(NodeTypeName, attr_name)` pairs, used throughout as the `parents` argument.
- `relocate(tree)` — re-roots the same path into a different tree (used by `AstChecker`).
- `unknown_attr(attr, index=None)` — create a child ref whose node is not yet known (used during generation before the child is placed).
- `new_child(value, attr, index=None)` — create a child ref after placement.

During list generation, `field_length` records the selected length on the parent
reference. Shared placement rules use it to identify the last child without
looking ahead in an incomplete AST or adding checker-specific selection logic.

### `AstGenerator`  (`_generator.py`)

Abstract base class for generation.  Subclasses override hooks:

| Method | Purpose |
|--------|---------|
| `probability_try(node, parents, child_name)` | Return weight for `child_name` at this position, or `raise Invalid` to forbid it |
| `probability(node, parents, child_name)` | Wraps `probability_try`, converts `Invalid` → 0 |
| `generate_field(node, attr, context, generate)` | Decide when to generate a field |
| `finish_generation(tree, context)` | Complete the outer scope and drain deferred bodies |
| `same_length()` | Declare which attribute pairs must have the same list length (e.g. `Compare.ops` / `Compare.comparators`) |
| `min_attr_length(type_name, attr_name)` | Minimum list length for an attribute |
| `none_allowed(parent, parents)` | Whether a `?`-quantity field may be `None` here |
| `allowed_placements(child, quantity, context)` | Shared allowed decisions for fields (`Placement.CHILD` or `Placement.NONE`) |
| `builtin_choices(child, context)` | Shared finite allowed leaf values, or `None` for an unrestricted builtin |
| `builtin_values(child, context)` | Value domain with `generate(rand)` and `accepts(value)` methods, or `None` for legacy leaf generation |
| `prepare_node(node, context, attr_length, stop)` | Plan capture-bearing child slots using the chosen list lengths |
| `context_after(context, child_context, node, attr, index, value)` | Check completed fields and advance shared state without repairing the field |
| `use(condition=True)` | Guard restrictions so the valid-source probe can disable one reachable decision per run |
| `_should_place_none(child_node_ref, quantity, parent_node, parents)` | Whether to place `None` for an optional field (overridden in `AstChecker`) |
| `attr_length_provider(parent_node)` | Returns a closure `(attr_name, stop) → int` for list lengths |

Generation dispatches to:
- `generate_NodeType` — instantiate the node, then recursively generate each field.
- `generate_UnionNodeType` — pick one option by weighted random (`rand.choices`) or deterministically when only one option has non-zero probability.
  At the growth limit, preferred terminal types are checked first. Probe generators
  set `inspect_all_alternatives = True` to retain the complete alternative search.
- `generate_BuiltinNodeType` — produce a leaf value (identifier, int, string, or constant).

`Values` separates leaf generation from validation. The generator calls
`generate(rand)` and asserts `accepts(value)` on the result; the checker only calls
`accepts`. Domain selection resolves AST context first, keeping value classes
independent of `NodeRef` and scope state. `StringValues` handles nonempty string
parts of f-strings/templates, forbidden format-spec braces and the existing
pre-3.12 escape policy. Its checker accepts arbitrary matching strings, not just
the sampling alphabet. Probe generation can skip a domain and use the legacy
leaf generator without running the consistency assertion. Shared node-choice
rules exclude adjacent Constant text parts before placement. On parsers requiring
a format-spec text tail, the penultimate slot is reserved for an expression so
the final text slot cannot become impossible to fill.
`EscapeFreeConstants` selects expression constants directly under the legacy
pre-3.12 f-string escape policy; the checker applies the same value predicate.
String and bytes constants are no longer replaced after placement.
`PatternValues` shares literal-category selection and validation, including exact
singleton identity and real/imaginary numeric positions. MatchValue and
MatchSingleton nodes are never converted into one another after generation.
Mapping patterns collect completed literal keys in a per-pattern set. The value
domain excludes collisions when selecting a direct literal, unary operand or the
last component of a complex literal. Dynamic attribute keys are left to runtime.
Case guards are generated before patterns. Shared placement rules allow an
irrefutable pattern only in the final case (or a guarded case), and only in the
last OR alternative. Container subpatterns reset that restriction. Cases and OR
alternatives are never reordered or truncated after generation.

`Context.copy()` is a native shallow dictionary copy: scalar flags are local to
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

For unpacking targets, `probability_try_Starred` checks the already placed direct
elements of the current list/tuple. A second starred target is forbidden without
deleting any elements. Nested sequences are independent; expression unpacking
can still contain multiple starred elements. The checker uses the same rule
while rebuilding the target tree.

Format-spec limits count nested replacement fields, not literal/empty specs.
Each nested f-string/template literal starts its own count. A runtime parser
probe detects versions requiring trailing text after a format-spec replacement
field, including an empty trailing Constant on early Python 3.12. Shared value
and placement rules preserve this canonical parser shape.

Generated template interpolations use `str=None`, so the unparser derives text
from the expression even after scope repairs. Replayed interpolations may retain
explicit text; `context_after` checks that it represents the expression, conversion
and format spec once all interpolation fields are complete. No text repair is
needed in `fix_result`. The project's decompiler supports `str=None` even on
Python 3.14.0, unlike that version's standard-library unparser (CPython #138774).

Try nodes generate `finalbody` before `handlers`. Shared list bounds require
handlers when finally is empty and forbid `else` without handlers. A bare handler
is allowed only at the last planned position; `except*` always requires a type.
When compiler limits rule out handlers, ordinary try nodes must select finally.

`CompilerOrderTransformer` centralizes expression-scope traversal. Lambda defaults
and the first comprehension iterable are visited outside their body scope;
targets, filters and results follow compiler order (dict value before key).
Function and class bodies are queued on the enclosing lexical scope. Once that
scope is complete, declaration resolution exposes its visible bindings and starts
the queued bodies. Global and nonlocal names are selected there, or validated
there on replay. Walrus targets in comprehensions keep their identifier choice
pending until the iteration targets are known. The compiler-order walk completes
those names or validates the replayed choice before resolving declarations. An
iteration name may be reused by multiple for-clauses.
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
import fields and restricted through `builtin_choices`.

### `StdGenerator`  (`_codegen_rules.py`)

The production subclass.  Contains all the rules that make the generated code compilable:
- `probability_try` — encodes ~500 lines of AST grammar constraints (scope, f-strings, delete targets, comprehension restrictions, match statements, …).
- `allowed_placements`, `builtin_choices`, `probability_try` — select and check
  local field constraints, including expression contexts and conversion flags.
- `_finish_scope` — resolves pending walrus names and declarations, then drains
  deferred bodies.
- `same_length` — enforces same-length pairs for `Compare`, `Dict`, `MatchClass`, `MatchMapping`, `arguments`.

### `AstChecker`  (`_checker.py`)

A deterministic checker built on top of `StdGenerator`.  Given an existing `tree`, it "generates" by always choosing the same node as the target tree, then checks that the result equals the target.  This verifies that the tree satisfies all `StdGenerator` rules without randomness:

- `probability` returns 1 for the matching type, 0 for everything else.  If the match type has probability 0 according to `StdGenerator`, raises `_InvalidTree`.
- `attr_length_provider` reads lengths directly from the target tree, enforcing `same_length` constraints.
- `_should_place_none` checks whether the target field is actually `None` and validates that decision against the shared `allowed_placements` rules.
- `_choose_match_names` reads capture allocations from the target; the inherited `_split_required_match_names` validates them using the same bounds as random generation.
- `generate_BuiltinNodeType` checks the builtin type and any shared
  `builtin_choices`/`builtin_values` restrictions before copying the leaf value
  from the target.
- Invalid trees (wrong lengths, missing attributes, etc.) surface as `_InvalidTree`, `AttributeError`, or `IndexError` → `check()` returns `False`.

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

`TestSamples` loads both directories and always compares
`is_valid_ast(tree) == is_valid_python(tree)`. Directory names describe the
sample's origin, not its expected validity: the same sample may be valid on one
Python version and invalid on another.

`is_valid_python` requires the original AST and its generated source to compile,
and a normalized `unparse`/`parse` round-trip to preserve the AST. Existing quote,
type-ignore, and template-text normalizations remain part of this definition.
Represented Python programs are never executed. AST fixtures are evaluated only
to construct their trees.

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

1. **Grammar constraints** go in `StdGenerator.probability_try` (`_codegen_rules.py`).  `raise Invalid` forbids a child; returning a positive float allows it.  The `inside()` helper checks the ancestor chain.

2. **Local field constraints** use `allowed_placements`, `builtin_choices`, or
   `probability_try`: generation selects permitted values and the checker checks
   those same rules. Prefer these over adding post-placement repairs to `fix`.
   Remaining repairs receive the node and its parent context.

3. **Lexical-scope completion** runs in `StdGenerator._finish_scope`. Keep local
   constraints in the shared field and node rules.

4. **List-length constraints** go in `StdGenerator.same_length` (and in `AstChecker.attr_length_provider` which reads them automatically).

5. **New AST node types** must be added to `static_type_info.py` with the correct `NodeType` / `UnionNodeType` entries.  The `_deleteTargets` pseudo-union is an example of a synthetic union used to restrict which node types may appear in a specific position.

6. **Pattern captures** use shared allocation bounds and post-placement checks in `StdGenerator`. Override selection hooks in `AstChecker`, not the validation rules. Duplicate captures, inconsistent OR alternatives, and unfulfilled capture budgets raise `Invalid` in both paths.

---

## Common Pitfalls

- **`parents` vs `node_ref`** — `parents` is `list[tuple[str, str]]` (the ancestor chain), `node_ref` is the corresponding `NodeRef`.  They must be kept in sync: `node_ref.all_parents() == parents` is asserted in `StdGenerator.probability_try`.  When passing a child `NodeRef` to `generate_impl`, use `node_ref.unknown_attr(attr_name, index)` so the child's `all_parents()` will equal `new_parents`.

- **Enumerate order** — `for i, e in enumerate(value)` (not `e, i`).

- **`AstChecker.rand`** — always raises `AssertionError`.  Any code path that calls `self.rand` in `AstChecker` is a bug.  Use `_should_place_none` or override the relevant `generate_*` method.

---

## CI / Tooling

- **Hatch** — build, test, and type-check environments.
- **mypy** — strict type checking across all supported Python versions via `hatch run types:check`.
- **commitizen** — conventional commits and changelog generation.
- **cogapp** — inline code generation in `*.md` files (`hatch run cog:update`).

---

## Agent Rules

- **Always run `uv run run_all.py` before committing.** This runs the test suite across all supported Python versions (3.9 – 3.15) and must be fully green before any commit.
