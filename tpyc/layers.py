"""The compiler's import layers: which layer each `tpyc` module belongs to
and the order between them (shared < ast < frontend < sema < thir core <
thir lowering < mir / thir emit < codegen < driver)."""

from __future__ import annotations

RANK = {
    "shared": 0, "ast": 0.5, "frontend": 1, "sema": 2, "interop": 2,
    "thir_core": 3, "thir_lower": 3.5, "mir": 4, "thir_emit": 4,
    "thir_pipeline": 4.5, "codegen": 5, "interop_emit": 5, "driver": 6,
}
FORBIDDEN = {("mir", "thir_emit"), ("thir_emit", "mir"), ("mir", "sema"),
             ("mir", "thir_lower"), ("thir_emit", "sema"),
             ("thir_emit", "thir_lower")}
SOFT = {("codegen", "sema"), ("codegen", "thir_lower"), ("codegen", "ast"),
        ("mir", "ast"), ("thir_emit", "ast"), ("interop_emit", "sema")}
TOP = {
    "typesys": "shared", "type_def_registry": "shared", "identity_map": "shared",
    "diagnostics": "shared", "qnames": "shared", "module_names": "shared",
    "namespace": "shared", "scc": "shared", "cycle_detection": "shared",
    "toolchain": "shared", "cpp_template": "shared", "facts": "shared",
    "cpp_names": "shared", "codegen_error": "shared",
    "compilation_context": "shared", "frontend_diagnostics": "shared",
    "resumable_shape": "shared", "holders": "shared", "symbol_binding": "shared",
    "frame_capture": "shared",
    "coercions": "sema", "emitted_members": "sema", "macro_api": "sema",
    "temp_schedule": "thir_core", "import_order": "driver",
    "value_category": "sema", "prescan": "sema", "liveness": "sema",
    "run_bindings": "ast", "module_run": "ast", "outer_names": "ast", "placement": "sema",
    "storage_trace": "sema", "macro_loader": "sema",
    "macro_state": "shared",
    "mir_diagnostics": "mir", "mir_workspace": "mir",
    "frontend_plugin": "frontend",
    "compiler": "driver", "cli": "driver", "repl": "driver",
    "repl_backends": "driver", "build_cache": "driver", "_build_hook": "driver",
    "explain": "driver", "dump_types": "driver", "install_docs": "driver",
    "layers": "shared",
    "__main__": "driver", "__init__": "shared",
}


def layer_of(rel: str) -> str:
    parts = rel.split("/")
    head = parts[0]
    if rel in ("parse", "parse/nodes"):
        return "ast"
    if head in ("parse", "frontend_ir"):
        return "frontend"
    if head == "sema":
        return "sema"
    if rel == "interop/extension":
        return "interop_emit"
    if rel == "interop/module_validators":
        return "driver"
    if head == "interop":
        return "interop"
    if head == "mir":
        return "mir"
    if head == "codegen_cpp":
        return "codegen"
    if head == "modules":
        return "shared"
    if head == "build":
        return "driver"
    if rel in ("thir", "thir/constants", "thir/dump"):
        return "thir_pipeline"
    if head == "thir":
        if len(parts) > 1 and parts[1] == "lower":
            return "thir_lower"
        if len(parts) > 1 and parts[1] in ("emit", "emit_signature"):
            return "thir_emit"
        return "thir_core"
    return TOP.get(head, "UNCLASSIFIED")


def layer_of_module(module: str) -> str:
    """`layer_of` for a dotted module name (`tpyc.sema.record_traits`);
    UNCLASSIFIED outside the tpyc package."""
    if module != "tpyc" and not module.startswith("tpyc."):
        return "UNCLASSIFIED"
    rel = module.removeprefix("tpyc.").replace(".", "/")
    return layer_of("__init__" if module == "tpyc" else rel.removesuffix("/__init__"))
