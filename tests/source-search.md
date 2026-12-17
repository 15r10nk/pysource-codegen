# Which restrictions should the source probe relax together?

[The source probe](find_valid_source.py) looks for text that passes
[Python validation](_validation.py) but whose parsed AST the checker rejects.
Each trial skips one reachable restriction or forces one rejected union member.
A union choice can bypass multiple reasons for rejecting that member.
Later field and scope checks still run.

## Decisions that need to work together

Consider a class pattern with a mapping that binds only its remainder.

```python
match x:
    case C({**rest}):
        pass
```

The class needs zero keyword attributes and the mapping needs zero keys.
Both lists used to be forced nonempty when captures were pending. Neither
decision went through `use()`, so disabling two rules would still miss it.
The shared list bounds now account for positional subpatterns and the
mapping's optional remainder. This shape can occur in ordinary generation.

Similarly, the meaning of `x: (yield 1)` at module level on Python 3.9
depends on a preceding `from __future__ import annotations`. Generating
the directive requires a particular module, feature and position. Those
choices belong in ordinary import generation. A search can then explore
the annotation in the resulting context.

## Paired mutation experiment

On CPython 3.15.2 at commit `56df6d2`, a diagnostic run used 10,000 odd
seeds drawn with `2 * rng.randrange(5_000_000_000) + 1` from
`random.Random(38192765)` with `PYTHONHASHSEED=0` and the normal search
limits. For each eligible first decision on the unmodified probe path,
the experiment compared two trials using the same seed. One disabled
only the first decision. The other also disabled the first matching
follow-up check on the same owning AST node. No generated program ran.

| First decision relaxed | Follow-up check | First decisions | Follow-up reached | Outcome after relaxing both |
| --- | --- | ---: | ---: | --- |
| Generate explicit interpolation text | Text agrees with the interpolation | 1,928 | 1,823 | 1,438 failed to unparse, 385 failed to parse |
| Sample a pattern literal inside a mapping without its value domain | Literal keys are unique within that mapping | 529 | 4 | All four failed Python validation |
| Force a rejected `MatchAs` | Require a nested pattern in a refutable position | 1,467 | 1,467 | All failed Python validation |

In each case where the second check applied, the single mutation had
already caused generation to raise `Invalid`. Skipping the follow-up
exposed malformed text, duplicate keys or unreachable patterns.
The experiment also exposed a failure while generating the right side
of a complex literal after mutating its left side. The source probe now
rejects non-real offsets before doing arithmetic.

These results support keeping one mutation per trial for these three pairs.
They do not establish that single mutations cover the whole grammar. For
a new suspected dependency, first check whether both choices are available
to the sampler. Then compare a single mutation with a second decision on
the same node or scope. Keep any counterexample as a standalone sample.
