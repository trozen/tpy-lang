"""How the blocks of a body are written."""

from __future__ import annotations

from typing import Any

from tpy_thir import ClassType, FunctionDecl, Program
from tpy_thir import to_text as thir_text

from ..model.blocks import (
    Branch, Catch, Drop, End, Fail, Goto, Invoke, MirBody, Return, Suspend, Switch, SwitchClass,
)


def body_text(program: Program, fn: FunctionDecl, b: MirBody) -> str:
    # The names of the body, which has locals of its own.
    inside = FunctionDecl(fn.id, fn.params, fn.result, (), fn.kind, fn.type_params, b.locals,
                          may_interrupt=fn.may_interrupt)

    def show(x: Any) -> str:
        return thir_text(x, program, inside)

    def number(x: Any) -> str:
        return f"#{x.number} " if x.number is not None else ""

    def catch(kind: str, c: Catch | None) -> str:
        return f", {kind} {c.error.name} -> bb{c.block}" if c is not None else ""

    def case(c: int | str | ClassType) -> str:
        return str(c) if isinstance(c, int) else f".{c}" if isinstance(c, str) else show(c)

    def end(e: End) -> str:
        if isinstance(e, Goto):
            return f"goto bb{e.block}"
        if isinstance(e, Branch):
            return f"branch {show(e.cond)} ? bb{e.then} : bb{e.orelse}"
        if isinstance(e, (Switch, SwitchClass)):
            head = (f"switch {show(e.value)}" if isinstance(e, Switch) else
                    f"switch class {e.error.name}")
            ways = [f"{case(c)} -> bb{k}"
                    for c, k in e.cases]
            ways += [f"default -> bb{e.default}"] if e.default is not None else []
            return f"{head}: {', '.join(ways)}"
        if isinstance(e, Return):
            return "return" + (f" {show(e.value)}" if e.value is not None else "")
        if isinstance(e, Fail):
            return f"fail {e.error.name}"
        if isinstance(e, Invoke):
            into = f"{show(e.into)} = " if e.into is not None else ""
            return (f"invoke {into}{show(e.what)}, ok -> bb{e.ok}"
                    f"{catch('returned', e.returned)}{catch('thrown', e.thrown)}")
        if isinstance(e, Suspend):
            return (f"suspend {show(e.value)}, resumed -> bb{e.resumed}, "
                    f"abandoned -> bb{e.abandoned}")
        raise TypeError(f"no end of a block: {e!r}")

    out = [f"body {show(fn.id)}"]
    if b.locals:
        out.append("  locals " + ", ".join(map(show, b.locals)))
    for k, block in enumerate(b.blocks):
        out.append(f"  bb{k}:")
        for s in block.statements:
            out.append("    " + (f"{number(s)}drop {show(s.place)}" if isinstance(s, Drop)
                                 else show(s)))
        out.append(f"    {number(block.end)}{end(block.end)}")
    return "\n".join(out) + "\n"
