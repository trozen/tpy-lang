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
import re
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

from tpyc.compilation_context import activate_compiler
from tpyc.facts import FactState
from tpyc.identity_map import IdentityMap
from tpyc.testing import refusal_problem, said_by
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
    config.addinivalue_line(
        "markers", "needs_backend: fails until a backend compiles the program")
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


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if (item.get_closest_marker("needs_backend") is None or report.skipped
            or call.when == "teardown" or (call.when == "setup" and report.passed)):
        return report
    if report.passed:
        report.outcome = "failed"
        report.longrepr = "a backend compiles the program now: remove the needs_backend mark"
        return report
    # Without pytest's repr of the operands, which quotes the output again, cut.
    message = re.split(r"^assert ", said_by(call.excinfo.value), maxsplit=1, flags=re.MULTILINE)[0]
    problem = refusal_problem("\n".join(
        [message, *(text for _title, text in report.sections)]))
    if problem is None:
        report.outcome = "skipped"
        report.wasxfail = "not yet working: the backend does not compile the program"
    else:
        report.sections.append(("needs_backend", problem))
    return report


@pytest.fixture(autouse=True)
def _reset_compilation_globals():
    clear_all_compilation_state()
    with activate_compiler(_TestCompilerContext()):  # type: ignore[arg-type]
        yield
