"""Root-level pytest conftest.

Per-test setup: clears the few remaining module-level globals (see
``clear_all_compilation_state``) and activates a fresh
``_TestCompilerContext`` for unit tests that don't construct a real
``Compiler``. ``Compiler.compile()`` activates its own instance on top
during compilation; the activation stack is re-entrant.

Tests that inspect post-compile state still need to wrap the
inspection in ``activate_compiler(compiler)`` -- see the
``_protocol_registry`` fixture for the canonical pattern.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import pytest

# Set before tpyc is imported: under the test harness an expression whose
# analysis runs twice outside a trial is an internal error.
os.environ.setdefault("TPY_ASSERT_ANALYZED_ONCE", "1")
# Likewise a slot step that writes a record at a slot that does not commit.
os.environ.setdefault("TPY_ASSERT_SLOT_EFFECTS", "1")
# Likewise an inference carrier (`ExactBorrow`) inside a committed type.
os.environ.setdefault("TPY_ASSERT_BINDER_CARRIERS", "1")
# Likewise a plain assignment to a managed fact, or a publish by a module
# that is not the fact's provider (tpyc/facts).
os.environ.setdefault("TPY_FACT_CHECKS", "1")
# Likewise a per-call callee view whose parameters its binding does not
# give (tpyc/sema/call_binding.py).
os.environ.setdefault("TPY_ASSERT_CALL_BINDINGS", "1")
# Likewise a published parameter declaration other than its declaration's
# (tpyc/thir/signature.py).
os.environ.setdefault("TPY_ASSERT_PARAM_DECLS", "1")

from tpyc.compilation_context import activate_compiler
from tpyc.facts import FactState
from tpyc.identity_map import IdentityMap
from tpyc.typesys import BUILTIN_RETURN_EXCEPTIONS, RenderEnv, clear_all_compilation_state


@dataclass
class _TestCompilerContext:
    """Stand-in for ``Compiler`` carrying just the per-compilation fields
    that ``activate_compiler``-aware helpers read or write. Mirror new
    ``Compiler._init_shared`` fields here when adding them."""
    namespace_map: dict[str, str] = field(default_factory=dict)
    include_path_map: dict[str, str] = field(default_factory=dict)
    return_exception_names: set[str] = field(
        default_factory=lambda: set(BUILTIN_RETURN_EXCEPTIONS)
    )
    protocol_modules: dict[str, str] = field(default_factory=dict)
    render_env: RenderEnv = RenderEnv.EMPTY
    union_display_names: dict[Any, str] = field(default_factory=dict)
    union_wrapper_index: dict[Any, Any] = field(default_factory=dict)
    dynamic_type_defs: dict[str, Any] = field(default_factory=dict)
    dynamic_created_qnames: set[str] = field(default_factory=set)
    _thir_face_witnesses: dict[str, int] = field(default_factory=dict)
    _thir_face_journal: dict[str, int] | None = None
    _thir_reject_reason: str | None = None
    _thir_reject_detail: str | None = None
    _thir_reject_loc: Any = None
    _thir_reject_by_node: dict[int, str] = field(default_factory=dict)
    _thir_arg_reached: dict[tuple[str, str], int] = field(
        default_factory=dict)
    facts: FactState = field(default_factory=FactState)
    nested_def_of: IdentityMap = field(default_factory=IdentityMap)


def pytest_addoption(parser):
    # Here, not in tests/conftest.py, so a run of tpyc/ alone knows it too.
    parser.addoption(
        "--shard",
        default=None,
        metavar="I/N",
        help="Run slice I of N disjoint slices of the collected tests (a slow CI row as N jobs).",
    )


def _parse_shard(spec: str) -> tuple[int, int]:
    try:
        i, n = (int(p) for p in spec.split("/"))
    except ValueError:
        raise pytest.UsageError(f"--shard expects I/N, got {spec!r}") from None
    if not 1 <= i <= n:
        raise pytest.UsageError(f"--shard {spec}: need 1 <= I <= N")
    return i, n


def pytest_configure(config):
    # Checked here, on the controller: an xdist worker that hits a usage
    # error only dies, without the message.
    if config.getoption("--shard") is not None:
        _parse_shard(config.getoption("--shard"))


# Last, so -k / -m have filtered first and the slices stay balanced.
@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    # Every n-th id of the sorted distinct ids: each process (controller,
    # xdist worker) slices the same collection alike, the slices are
    # disjoint and cover everything, and each test group spreads over all.
    spec = config.getoption("--shard")
    if spec is None:
        return
    i, n = _parse_shard(spec)
    keep = {nid for k, nid in enumerate(sorted({it.nodeid for it in items}))
            if k % n == i - 1}
    deselected = [it for it in items if it.nodeid not in keep]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [it for it in items if it.nodeid in keep]


@pytest.fixture(autouse=True)
def _reset_compilation_globals():
    clear_all_compilation_state()
    with activate_compiler(_TestCompilerContext()):  # type: ignore[arg-type]
        yield
