"""Every reader of the receiver-readonly facts, classified.

`declared_readonly` is what the declaration says (registration and method
expansion write it); `emits_const` is whether the C++ member is const;
`receiver_unwritten` is the write record's answer that a call leaves the
receiver unwritten (declared, or proven by the Phase-2 inference, which sets
the write fact only: the C++ const is never inferred). A
reader is one of: DECLARATION (sets or carries the declared fact),
ACCEPTANCE (may a readonly receiver / argument run this), SELECTION (which
variant runs), EMISSION (the C++ spelling), EFFECT (what a call may write),
INFERENCE (the Phase-2 inference that proves both). ACCEPTANCE and SELECTION readers answer from the declaration only; EFFECT
readers from the write fact only.
"""

import ast
import pathlib

DECLARATION = "declaration"
ACCEPTANCE = "acceptance"
SELECTION = "selection"
EMISSION = "emission"
EFFECT = "effect"
# The Phase-2 inference: writes the write fact.
INFERENCE = "inference"

EMITTED = frozenset({"emits_const", "emits_whole_const"})
WRITE_FACT = frozenset({"receiver_unwritten", "whole_unwritten"})
FACTS = ("declared_readonly", "readonly_causes", "declares_whole_readonly",
         *sorted(EMITTED), *sorted(WRITE_FACT))

READERS: dict[tuple[str, str], str] = {
    ("tpyc/thir/signature.py", "result_decl"): EMISSION,
    ("tpyc/thir/signature.py", "_declaration_facts"): DECLARATION,
    ("tpyc/thir/signature.py", "_param_types"): DECLARATION,
    ("tpyc/thir/lower/callables.py", "method_stub_callee"): EMISSION,
    ("tpyc/thir/lower/callables.py", "stub_declaration"): EMISSION,
    ("tpyc/frame_capture.py", "capture_const_names"): EMISSION,
    ("tpyc/codegen_cpp/records.py", "_gen_record_decl"): EMISSION,
    ("tpyc/emitted_members.py", "clone_families"): EMISSION,
    ("tpyc/emitted_members.py", "readonly"): EMISSION,
    ("tpyc/interop/extension.py", "_ast_method"): EMISSION,
    ("tpyc/interop/sema_validators.py", "warn_export_class_return_alias"): EMISSION,
    ("tpyc/macro_api.py", "first_param"): ACCEPTANCE,
    ("tpyc/macro_api.py", "_signature"): DECLARATION,
    ("tpyc/macro_api.py", "function"): DECLARATION,
    ("tpyc/macro_api.py", "methods"): DECLARATION,
    ("tpyc/parse/nodes.py", "__post_init__"): DECLARATION,
    ("tpyc/parse/parser.py", "_parse_function"): DECLARATION,
    ("tpyc/parse/parser.py", "_parse_method"): DECLARATION,
    ("tpyc/sema/alias_rebind.py", "refusal"): ACCEPTANCE,
    ("tpyc/sema/analyzer.py", "_resolve_body_params"): ACCEPTANCE,
    ("tpyc/sema/analyzer.py", "bind_receiver"): ACCEPTANCE,
    ("tpyc/sema/analyzer.py", "_check_slot_forms"): ACCEPTANCE,
    ("tpyc/sema/analyzer.py", "_decide_const_withheld"): DECLARATION,
    ("tpyc/sema/analyzer.py", "_member_causes"): DECLARATION,
    ("tpyc/sema/analyzer.py", "_const_value_type_members"): EMISSION,
    ("tpyc/sema/analyzer.py", "_override_writes_nothing"): EFFECT,
    ("tpyc/sema/call_lends.py", "_sources"): EFFECT,
    ("tpyc/sema/calls.py", "_analyze_print_call"): DECLARATION,
    ("tpyc/sema/calls.py", "_analyze_tpy_copy"): DECLARATION,
    ("tpyc/sema/calls.py", "_analyze_tpy_own_iter"): DECLARATION,
    ("tpyc/sema/calls.py", "_analyze_typing_cast"): DECLARATION,
    ("tpyc/sema/calls.py", "_builtin_function_overloads"): ACCEPTANCE,
    ("tpyc/sema/calls.py", "_isinstance_function_info"): DECLARATION,
    ("tpyc/sema/calls.py", "_readonly_slot"): ACCEPTANCE,
    ("tpyc/sema/calls.py", "_stamp_construction"): DECLARATION,
    ("tpyc/sema/calls.py", "analyze_call"): DECLARATION,
    ("tpyc/sema/calls.py", "analyze_callable_value_call"): DECLARATION,
    ("tpyc/sema/calls.py", "resolve_pending_copy_receiver_calls"): EFFECT,
    ("tpyc/sema/calls.py", "resolve_pending_match_subject_checks"): EFFECT,
    ("tpyc/sema/expressions.py", "_extract_awaitable_inner"): EFFECT,
    ("tpyc/sema/expressions.py", "_protocol_subscript_key"): DECLARATION,
    ("tpyc/sema/expressions.py", "_try_unbound_self_field_access"): ACCEPTANCE,
    ("tpyc/sema/compatibility.py", "_readonly_method_why"): ACCEPTANCE,
    ("tpyc/sema/iter_loans.py", "_declares_element_cursor"): ACCEPTANCE,
    ("tpyc/sema/iter_loans.py", "visit"): ACCEPTANCE,
    ("tpyc/sema/list_elem.py", "without_readonly_twins"): SELECTION,
    ("tpyc/sema/loop_frames.py", "_exit_body_write"): EFFECT,
    ("tpyc/sema/loop_frames.py", "call_write"): EFFECT,
    ("tpyc/sema/method_expansion.py", "_apply_implicit_auto_readonly"): DECLARATION,
    ("tpyc/sema/method_expansion.py", "_clone_auto_readonly"): DECLARATION,
    ("tpyc/sema/method_expansion.py", "_validate_self_annotation"): DECLARATION,
    ("tpyc/sema/method_expansion.py", "_stub_receiver_access"): DECLARATION,
    ("tpyc/sema/methods.py", "_analyze_super_method_call"): ACCEPTANCE,
    ("tpyc/sema/methods.py", "_analyze_unbound_self_method_call"): ACCEPTANCE,
    ("tpyc/sema/methods.py", "_is_readonly_method"): EFFECT,
    ("tpyc/sema/mutation_propagation.py", "receiver_must_be_mutable"): EFFECT,
    ("tpyc/sema/mutation_propagation.py", "infer_method_const"): INFERENCE,
    ("tpyc/sema/overloads.py", "rank_overload_candidates"): SELECTION,
    ("tpyc/sema/overloads.py", "_receiver_ranked"): SELECTION,
    ("tpyc/sema/overloads.py", "pins_const_receiver"): EMISSION,
    ("tpyc/sema/own_copy.py", "undeclared_view_iter"): ACCEPTANCE,
    ("tpyc/sema/protocols.py", "_meets_readonly"): ACCEPTANCE,
    ("tpyc/sema/protocols.py", "requirement_root"): DECLARATION,
    ("tpyc/sema/protocols.py", "requirement_view"): DECLARATION,
    ("tpyc/sema/protocols.py", "_requirement_info"): DECLARATION,
    ("tpyc/thir/testutil.py", "requirement_param_decls"): DECLARATION,
    ("tpyc/sema/protocols.py", "_matching_overloads"): ACCEPTANCE,
    ("tpyc/sema/protocols.py", "lookup_record_method"): SELECTION,
    ("tpyc/sema/receiver_calls.py", "_overload_invalidates"): EFFECT,
    ("tpyc/sema/receiver_calls.py", "_readonly_receiver_why"): ACCEPTANCE,
    ("tpyc/sema/receiver_calls.py", "call_mutates_receiver"): EFFECT,
    ("tpyc/sema/receiver_calls.py", "method_writes_receiver"): EFFECT,
    ("tpyc/sema/registration.py", "_build_function_info"): DECLARATION,
    ("tpyc/sema/registration.py", "_declared_native_members"): DECLARATION,
    ("tpyc/sema/registration.py", "_name_receiver_twin_frames"): EMISSION,
    ("tpyc/sema/registration.py", "_reject_same_param_overloads"): DECLARATION,
    ("tpyc/sema/registration.py", "_validate_element_access"): DECLARATION,
    ("tpyc/sema/registration.py", "_register_record"): DECLARATION,
    ("tpyc/sema/registration.py", "_require_readonly_stub_params"): DECLARATION,
    ("tpyc/sema/registration.py", "_require_unwritten_stub_param"): DECLARATION,
    ("tpyc/sema/statements.py", "_analyze_with"): EFFECT,
    ("tpyc/sema/statements.py", "_enforce_readonly_assignment_target"): ACCEPTANCE,
    ("tpyc/sema/type_ops.py", "substitute_method_type_params"): DECLARATION,
    ("tpyc/sema/type_ops.py", "_infer_protocol_type_arg_structurally"): SELECTION,
    ("tpyc/thir/lower/callables.py", "method_callee"): EMISSION,
    ("tpyc/thir/lower/callables.py", "method_receiver"): EMISSION,
    ("tpyc/thir/lower/frame.py", "_receiver"): EMISSION,
    ("tpyc/thir/lower/expressions.py", "_body_self_receiver"): EMISSION,
    ("tpyc/thir/lower/expressions.py", "_landed_operands"): EMISSION,
    ("tpyc/thir/lower/functions.py", "lower_function"): EMISSION,
    ("tpyc/thir/lower/resumable.py", "_lower_resumable"): EMISSION,
    ("tpyc/thir/validate.py", "_check_frame_receiver"): EMISSION,
    ("tpyc/typesys.py", "__post_init__"): DECLARATION,
    ("tpyc/typesys.py", "declares_no_writes"): EFFECT,
    ("tpyc/typesys.py", "whole_unwritten"): EFFECT,
    ("tpyc/typesys.py", "declares_whole_readonly"): DECLARATION,
    ("tpyc/typesys.py", "declared_param"): DECLARATION,
    ("tpyc/typesys.py", "param_type_as_declared"): DECLARATION,
    ("tpyc/typesys.py", "declares_readonly_receiver"): ACCEPTANCE,
    ("tpyc/typesys.py", "param_unwritten_by_declaration"): ACCEPTANCE,
    ("tpyc/typesys.py", "emits_whole_const"): EMISSION,
    ("tpyc/typesys.py", "pack_emits_const"): EMISSION,
    ("tpyc/parse/nodes.py", "declares_whole_readonly"): DECLARATION,
    ("tpyc/parse/nodes.py", "emits_whole_const"): EMISSION,
}


_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _readers() -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for path in sorted((_ROOT / "tpyc").rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        rel = str(path.relative_to(_ROOT))

        def visit(node: ast.AST, fn: str) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    visit(child, child.name)
                    continue
                name = (child.attr if isinstance(child, ast.Attribute)
                        else child.arg if isinstance(child, ast.keyword) else None)
                if name in FACTS:
                    found.setdefault((rel, fn), set()).add(name)
                visit(child, fn)

        visit(ast.parse(path.read_text()), "<module>")
    return found


def test_every_reader_is_classified() -> None:
    found = _readers()
    assert sorted(set(found) - set(READERS)) == []
    assert sorted(set(READERS) - set(found)) == []


def test_acceptance_reads_the_declaration() -> None:
    found = _readers()
    for key, kind in READERS.items():
        if kind in (ACCEPTANCE, SELECTION):
            assert not found[key] & (EMITTED | WRITE_FACT), key


def test_effect_reads_the_write_fact() -> None:
    found = _readers()
    for key, kind in READERS.items():
        if kind == EFFECT:
            assert not found[key] & EMITTED, key
        elif kind == EMISSION:
            assert not found[key] & WRITE_FACT, key


def test_inference_writes_no_declaration() -> None:
    # The inference proves the write fact alone: neither the declaration
    # nor the C++ const.
    found = _readers()
    assert found[("tpyc/sema/mutation_propagation.py", "infer_method_const")] == {
        "receiver_unwritten"}


# The declaration's homes: the parser builds it, registration resolves it
# (`@pure`, a frozen class, an implicitly readonly dunder), method expansion
# clones it.
_DECLARED_WRITERS = {"tpyc/parse/parser.py", "tpyc/sema/registration.py",
                     "tpyc/sema/method_expansion.py"}


def test_declared_readonly_is_assigned_only_where_declared() -> None:
    assigned: set[str] = set()
    for path in sorted((_ROOT / "tpyc").rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target]
                       if isinstance(node, (ast.AugAssign, ast.AnnAssign))
                       else [])
            if any(isinstance(t, ast.Attribute) and t.attr == "declared_readonly"
                   for t in targets):
                assigned.add(str(path.relative_to(_ROOT)))
    assert assigned <= _DECLARED_WRITERS, sorted(assigned - _DECLARED_WRITERS)


# The diagnostic helper that asks which members fill a `@readonly`
# requirement by signature alone, to word a refusal. Selection and
# acceptance never ask it: they read the declaration.
_UNDECLARED_READONLY_ASKERS = {
    ("tpyc/sema/protocols.py", "plain_readonly_fill"),
}


def test_undeclared_readonly_mode_only_words_refusals() -> None:
    entered: set[tuple[str, str]] = set()
    for path in sorted((_ROOT / "tpyc").rglob("*.py")):
        if path.name.startswith("test_"):
            continue
        rel = str(path.relative_to(_ROOT))

        def visit(node: ast.AST, fn: str) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    visit(child, child.name)
                    continue
                if (isinstance(child, ast.Attribute)
                        and child.attr in ("_ignoring_undeclared_readonly",
                                           "_ignoring_undeclared")):
                    entered.add((rel, fn))
                visit(child, fn)

        visit(ast.parse(path.read_text()), "<module>")
    # The mode's own home: the flag, its context manager, the member
    # match and the receiver question that read it.
    entered -= {("tpyc/sema/protocols.py", "__init__"),
                ("tpyc/sema/protocols.py", "_ignoring_undeclared_readonly"),
                ("tpyc/sema/protocols.py", "_matching_overloads"),
                ("tpyc/sema/protocols.py", "_asks_readonly_receiver")}
    assert entered == _UNDECLARED_READONLY_ASKERS, sorted(
        entered ^ _UNDECLARED_READONLY_ASKERS)
