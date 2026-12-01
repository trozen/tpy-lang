"""Publishing managed facts on info objects a unit test builds by hand, and
the compilation stand-in a test opens a solve under."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

from ..compilation_context import activate_compiler
from . import FactState, at_seal, facts_of


def publish_for_test(obj: Any, **values: Any) -> Any:
    """Publish each `attr=value` on `obj` as its provider would; returns
    `obj`. The provider-identity check admits this module."""
    facts = facts_of(type(obj))
    with at_seal("test"):
        for attr, value in values.items():
            facts[attr].publish(obj, value)
    return obj


@contextmanager
def fact_scope() -> Iterator[SimpleNamespace]:
    """An active compilation for a test that runs a provider's solve outside
    a compile: a fresh fact state and nothing else."""
    stub = SimpleNamespace(facts=FactState())
    with activate_compiler(stub):  # type: ignore[arg-type]
        yield stub
