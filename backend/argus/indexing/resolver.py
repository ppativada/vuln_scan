"""Symbol table and relationship resolution for one repository version.

The symbol table holds only declarations (ids, names, hierarchy), never ASTs, so it stays
small even for large repositories; call sites are resolved file by file against it.

Confidence scale used for inferred relationships (documented in docs/DATABASE.md):

* 1.0   deterministic by PHP name-resolution rules (fully qualified name, exact match)
* 0.9   ``$this``/``self``/class-name target found in the class hierarchy (an override in a
        subclass could still win at runtime)
* 0.8   receiver type inferred locally (``$x = new Foo``, typed parameter)
* 0.4   receiver unknown, but exactly one method with that name exists in the repository
* 0.0   not resolved (dynamic call, ambiguous name, unknown receiver)
"""

from __future__ import annotations

import posixpath
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from argus.models.enums import CallKind, CallTarget


@dataclass
class ClassInfo:
    id: uuid.UUID
    fqn: str
    kind: str
    extends: list[str]
    traits: list[str]


@dataclass
class Resolution:
    target: CallTarget
    resolution: str
    confidence: float
    callee_fqn: str | None = None
    function_id: uuid.UUID | None = None
    candidate_count: int | None = None


@dataclass
class SymbolTable:
    internal_functions: frozenset[str]
    functions: dict[str, list[uuid.UUID]] = field(default_factory=lambda: defaultdict(list))
    classes: dict[str, list[ClassInfo]] = field(default_factory=lambda: defaultdict(list))
    methods: dict[tuple[str, str], uuid.UUID] = field(default_factory=dict)
    methods_by_name: dict[str, list[uuid.UUID]] = field(default_factory=lambda: defaultdict(list))
    closures: dict[tuple[str, int], list[uuid.UUID]] = field(
        default_factory=lambda: defaultdict(list)
    )
    function_fqn: dict[uuid.UUID, str] = field(default_factory=dict)
    files: dict[str, uuid.UUID] = field(default_factory=dict)

    # ------------------------------------------------------------- registration

    def add_class(self, info: ClassInfo) -> None:
        self.classes[info.fqn.lower()].append(info)

    def add_function(
        self,
        fid: uuid.UUID,
        kind: str,
        fqn: str,
        name: str | None,
        class_fqn: str | None,
        rel_path: str,
        start_line: int,
    ) -> None:
        self.function_fqn[fid] = fqn
        if kind == "function":
            self.functions[fqn.lower()].append(fid)
        elif kind == "method" and class_fqn is not None and name is not None:
            self.methods.setdefault((class_fqn.lower(), name.lower()), fid)
            self.methods_by_name[name.lower()].append(fid)
        else:
            self.closures[(rel_path, start_line)].append(fid)

    # ------------------------------------------------------------------ lookups

    def has_class(self, fqn: str | None) -> bool:
        return fqn is not None and fqn.lower() in self.classes

    def find_function(self, fqn: str) -> uuid.UUID | None:
        ids = self.functions.get(fqn.lower().lstrip("\\"))
        # Several definitions happen with `if (!function_exists(..))` guards; the first
        # (path order) is used and the ambiguity is visible through the definitions list.
        return ids[0] if ids else None

    def find_method(self, class_fqn: str, method: str) -> tuple[uuid.UUID, str] | None:
        """Walk class -> traits -> parent chain. Returns (function id, how it was found)."""
        seen: set[str] = set()
        queue: list[tuple[str, str]] = [(class_fqn.lstrip("\\"), "class")]
        m = method.lower()
        while queue:
            cls, how = queue.pop(0)
            key = cls.lower()
            if key in seen or len(seen) > 50:
                continue
            seen.add(key)
            fid = self.methods.get((key, m))
            if fid is not None:
                return fid, how
            for info in self.classes.get(key, [])[:1]:
                queue.extend((t, "trait") for t in info.traits)
                queue.extend((p, "class_hierarchy") for p in info.extends)
        return None

    def find_closure(self, rel_path: str, line: int) -> uuid.UUID | None:
        ids = self.closures.get((rel_path, line))
        # Two closures starting on one line are indistinguishable by line: don't guess.
        return ids[0] if ids and len(ids) == 1 else None

    # ---------------------------------------------------------------- resolution

    def resolve_function_name(self, name: str, fallback: str | None) -> Resolution:
        if self.find_function(name) is not None:
            return Resolution(CallTarget.PROJECT, "exact", 1.0, name, self.find_function(name))
        if fallback is not None:
            fid = self.find_function(fallback)
            if fid is not None:
                return Resolution(CallTarget.PROJECT, "namespace_fallback", 1.0, fallback, fid)
            if fallback.lower() in self.internal_functions:
                return Resolution(CallTarget.INTERNAL, "internal", 1.0, fallback)
            return Resolution(CallTarget.EXTERNAL, "not_in_repository", 0.0, fallback)
        if name.lower().lstrip("\\") in self.internal_functions:
            return Resolution(CallTarget.INTERNAL, "internal", 1.0, name)
        return Resolution(CallTarget.EXTERNAL, "not_in_repository", 0.0, name)

    def resolve_method(
        self, class_fqn: str | None, class_ref: str | None, method: str | None
    ) -> Resolution:
        if method is None:
            return Resolution(CallTarget.UNKNOWN, "dynamic", 0.0)
        if class_fqn is not None:
            label = f"{class_fqn}::{method}"
            found = self.find_method(class_fqn, method)
            if found is not None:
                fid, how = found
                if class_ref == "variable":
                    how, conf = "local_type", 0.8
                elif how != "class" or class_ref in ("this", "static"):
                    # Found via a parent/trait, or late static binding: a subclass override
                    # could be the real target at runtime.
                    conf = 0.9
                else:
                    conf = 1.0
                return Resolution(
                    CallTarget.PROJECT, how, conf, self.function_fqn.get(fid, label), fid
                )
            if self.has_class(class_fqn):
                # Declared here but the method is not: inherited from a class outside the
                # repository, or handled by __call/__callStatic.
                return Resolution(CallTarget.EXTERNAL, "inherited_external", 0.0, label)
            return Resolution(CallTarget.EXTERNAL, "not_in_repository", 0.0, label)
        candidates = self.methods_by_name.get(method.lower(), [])
        if len(candidates) == 1:
            fid = candidates[0]
            return Resolution(
                CallTarget.PROJECT, "unique_method_name", 0.4, self.function_fqn.get(fid), fid, 1
            )
        if len(candidates) > 1:
            return Resolution(CallTarget.UNKNOWN, "ambiguous", 0.0, None, None, len(candidates))
        return Resolution(CallTarget.EXTERNAL, "unknown_receiver", 0.0, None, None, 0)

    def resolve_call(self, call: dict[str, Any]) -> Resolution:
        kind = call.get("kind")
        if call.get("dynamic") and kind in ("function", "static"):
            return Resolution(CallTarget.UNKNOWN, "dynamic", 0.0)
        if kind == "function":
            return self.resolve_function_name(str(call["name"]), call.get("fallback"))
        if kind == "new":
            cls = call.get("class")
            if cls is None:
                return Resolution(CallTarget.UNKNOWN, "dynamic", 0.0)
            label = f"{cls}::__construct"
            found = self.find_method(cls, "__construct")
            if found is not None:
                fid, how = found
                return Resolution(
                    CallTarget.PROJECT, how, 1.0 if how == "class" else 0.9, label, fid
                )
            if self.has_class(cls):
                return Resolution(CallTarget.PROJECT, "class_without_constructor", 1.0, label)
            return Resolution(CallTarget.EXTERNAL, "not_in_repository", 0.0, label)
        return self.resolve_method(call.get("class"), call.get("class_ref"), call.get("name"))

    # ----------------------------------------------------------------- callables

    def resolve_callable(
        self, value: dict[str, Any] | None, rel_path: str
    ) -> tuple[str | None, Resolution]:
        """Resolve a PHP callable value (string, [obj, 'm'], 'A::m', closure)."""
        if value is None:
            return None, Resolution(CallTarget.UNKNOWN, "missing", 0.0)
        t = value.get("t")
        if t == "str":
            text = str(value.get("v", ""))
            if "::" in text:
                cls_name, _, meth_name = text.partition("::")
                return text, self.resolve_method(cls_name, "name", meth_name)
            res = self.resolve_function_name(text, None)
            if res.target == CallTarget.PROJECT:
                res.resolution = "callable_string"
            return text, res
        if t == "closure":
            line = int(value.get("line", 0))
            fid = self.find_closure(rel_path, line)
            text = f"{{closure}}@{rel_path}:{line}"
            if fid is not None:
                return text, Resolution(CallTarget.PROJECT, "closure", 1.0, text, fid)
            return text, Resolution(CallTarget.UNKNOWN, "closure_ambiguous", 0.0, text)
        if t == "array":
            items = value.get("items") or []
            if len(items) == 2 and items[1]["v"].get("t") == "str":
                meth = str(items[1]["v"]["v"])
                obj = items[0]["v"]
                cls: str | None = None
                ref = "name"
                if obj.get("t") == "str":
                    cls = str(obj["v"])
                elif obj.get("t") == "var":
                    cls = obj.get("class")
                    ref = "this" if obj.get("name") == "this" else "variable"
                label_cls = cls or (f"${obj['name']}" if obj.get("t") == "var" else "?")
                text = f"{label_cls}::{meth}"
                if cls is None:
                    return text, self.resolve_method(None, None, meth)
                return text, self.resolve_method(cls, ref, meth)
        if t == "template":
            return str(value.get("v")), Resolution(CallTarget.UNKNOWN, "dynamic", 0.0)
        if t == "var":
            return f"${value.get('name')}", Resolution(CallTarget.UNKNOWN, "dynamic", 0.0)
        return None, Resolution(CallTarget.UNKNOWN, "unsupported_callable", 0.0)

    # ------------------------------------------------------------------ includes

    def resolve_include(
        self, template: str | None, rel_path: str
    ) -> tuple[uuid.UUID | None, str, float]:
        if not template:
            return None, "dynamic", 0.0
        here = posixpath.dirname(rel_path)
        t = template
        # {DIRNAME:{DIR}} -> parent directory, possibly nested.
        while t.startswith("{DIRNAME:"):
            depth = 0
            while t.startswith("{DIRNAME:"):
                t = t[len("{DIRNAME:") :]
                depth += 1
            if not t.startswith("{DIR}"):
                return None, "dynamic", 0.0
            close = "}" * depth
            rest = t[len("{DIR}") :]
            if not rest.startswith(close):
                return None, "dynamic", 0.0
            base = here
            for _ in range(depth):
                base = posixpath.dirname(base)
            t = "{DIR}" + rest[len(close) :]
            here = base
        if t.startswith("{DIR}"):
            cand = posixpath.normpath(posixpath.join(here, t[len("{DIR}") :].lstrip("/")))
            fid = self.files.get(cand)
            return (fid, "dir_relative", 0.95) if fid else (None, "file_not_found", 0.0)
        if "{" not in t:
            for base, how, conf in ((here, "relative_to_file", 0.6), ("", "relative_to_root", 0.5)):
                cand = posixpath.normpath(posixpath.join(base, t))
                if cand in self.files:
                    return self.files[cand], how, conf
            return None, "file_not_found", 0.0
        # Constant/variable prefix (ABSPATH . 'x.php', MY_PLUGIN_DIR . 'inc/a.php'):
        # accept a unique path-suffix match only.
        tail = t[t.rfind("}") + 1 :].lstrip("/")
        if "{" in tail or not tail or ("/" not in tail and "." not in tail):
            return None, "dynamic", 0.0
        matches = [
            fid for path, fid in self.files.items() if path == tail or path.endswith("/" + tail)
        ]
        if len(matches) == 1:
            return matches[0], "suffix_match", 0.5
        return None, "ambiguous" if matches else "file_not_found", 0.0


CALLBACK_INVOKERS: dict[str, int] = {
    # PHP built-ins that invoke a callable argument directly (argument index).
    "call_user_func": 0,
    "call_user_func_array": 0,
    "array_map": 0,
    "array_filter": 1,
    "array_walk": 1,
    "array_walk_recursive": 1,
    "array_reduce": 1,
    "usort": 1,
    "uasort": 1,
    "uksort": 1,
    "preg_replace_callback": 1,
    "iterator_apply": 1,
    "forward_static_call": 0,
    "forward_static_call_array": 0,
}


def callback_edge(
    symbols: SymbolTable, call: dict[str, Any], rel_path: str
) -> tuple[str | None, Resolution] | None:
    """For calls like ``array_map('fn', $x)`` return the invoked callable's resolution."""
    if call.get("kind") != "function" or call.get("dynamic"):
        return None
    name = str(call.get("fallback") or call.get("name") or "").lower().lstrip("\\")
    idx = CALLBACK_INVOKERS.get(name)
    if idx is None:
        return None
    args = call.get("args") or []
    if len(args) <= idx:
        return None
    text, res = symbols.resolve_callable(args[idx], rel_path)
    if res.target == CallTarget.UNKNOWN and res.resolution == "unsupported_callable":
        return None
    return text, res


__all__ = [
    "CALLBACK_INVOKERS",
    "CallKind",
    "ClassInfo",
    "Resolution",
    "SymbolTable",
    "callback_edge",
]
