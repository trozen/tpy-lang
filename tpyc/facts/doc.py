"""Render docs/FACTS.md from the fact registry: `uv run python -m tpyc.facts.doc`."""

from __future__ import annotations

from pathlib import Path

from . import compiler_facts, discover_providers

_HEADER = """# Managed compiler facts

Generated from the `@fact` declarations on the owner classes and the
`@provides` marks on their providers by `uv run python -m tpyc.facts.doc`; do
not edit by hand. The model -- kinds, seals, the provider rule,
`FactNotFinal`, `--explain-fact` / `--dump-facts` -- is in
docs/ARCHITECTURE.md "Fact model".

A fact is published once, by its provider, and is final at its seal: the
analyzer phase point named here, per module (`types[main]`), per import
component (`bodies`), or once per compilation (`workspace`). Readers read the
attribute on the owner class; a read before publication raises
`FactNotFinal`.

| Fact | Owner.attribute | Type | Kind | Seal | Provider |
|---|---|---|---|---|---|
"""


def render_facts_doc() -> str:
    discover_providers()
    rows = []
    details = []
    for fact in compiler_facts():
        provider = (f"{fact.provider}.{fact.provider_function}".removeprefix("tpyc.")
                    if fact.provider is not None else "(none)")
        forward = " (a view reads its root's)" if fact.forward_to_root else ""
        if fact.cycle_peer_default is not None:
            forward += (" (on an import-cycle peer before its seal, a read "
                        "answers a default: BUGS.md#import-cycle-peer-record-traits)")
        value_type = fact.value_type.strip("'\"").replace("|", "\\|")
        rows.append(f"| `{fact.name}` | `{fact.owner_name}.{fact.attr}` "
                    f"| `{value_type}` | {fact.kind.value} "
                    f"| `{fact.seal.label}` | `{provider}` |\n")
        details.append(f"- **`{fact.name}`**{forward}: {fact.doc}\n")
    return _HEADER + "".join(rows) + "\n" + "".join(details)


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[2] / "docs" / "FACTS.md"
    out.write_text(render_facts_doc())
