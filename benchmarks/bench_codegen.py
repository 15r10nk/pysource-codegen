"""Time batches of generated programs without executing their source."""

from pysource_codegen import generate
from pysource_codegen._codegen import generate_ast
from pysource_codegen._codegen import is_valid_ast

# The excluded seeds can produce nested f-strings outside the decompiler's support.
SEEDS = tuple(
    seed
    for seed in range(45)
    if seed not in {2, 10, 16, 17, 22, 23, 26, 30, 34, 35, 41, 42, 43}
)
LIMITS = {"default": {}, "node_limit_1000": {"node_limit": 1000}}

# Update the version when the seed corpus or timing workload changes.
version = "4"
params = list(LIMITS)
param_names = ["limits"]
number = 1
repeat = 3
rounds = 2
warmup_time = 0


def time_generate_ast(limits):
    options = LIMITS[limits]
    for seed in SEEDS:
        generate_ast(seed, **options)


def time_generate(limits):
    options = LIMITS[limits]
    for seed in SEEDS:
        generate(seed, **options)


class Checker:
    def setup(self, limits):
        self.trees = [generate_ast(seed, **LIMITS[limits]) for seed in SEEDS]

    def time_is_valid_ast(self, limits):
        for seed, tree in zip(SEEDS, self.trees):
            if not is_valid_ast(tree):
                raise AssertionError(f"Checker rejected the AST for seed {seed}")
