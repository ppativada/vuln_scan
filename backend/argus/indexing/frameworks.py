"""Framework-aware extraction: entry-point registrations and framework detection.

Registrations are *where the framework calls into the code*: WordPress hooks, AJAX and
REST handlers, shortcodes, admin pages; Laravel routes; Symfony route attributes and
annotations; Drupal hook implementations. Each records the registering call site, the
callback as written, the resolved callback (when the resolver can link it) and the
security-relevant arguments exactly as written (REST ``permission_callback``, admin page
capability, ``nopriv`` AJAX). Nothing here judges whether a registration is secure.
"""

from __future__ import annotations

import posixpath
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from argus.indexing.resolver import Resolution, SymbolTable


@dataclass
class Registration:
    framework: str
    kind: str
    line: int
    fn_key: int | None
    name: str | None
    callback_value: dict[str, Any] | None
    http_methods: list[str] | None = None
    details: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    # Set when the callback is already known (e.g. a Symfony route on a method).
    callback_fn_key: int | None = None


def value_text(v: dict[str, Any] | None) -> str | None:
    """Readable text for a summarised literal (used for names like hook names/paths)."""
    if v is None:
        return None
    t = v.get("t")
    if t in ("str", "template"):
        return str(v.get("v"))
    if t == "num":
        return str(v.get("v"))
    if t == "const":
        return f"{{CONST:{v.get('name')}}}"
    if t == "magic":
        return f"{{{str(v.get('name')).strip('_')}}}"
    if t == "var":
        return f"${v.get('name')}"
    if t == "prop":
        return f"${v.get('obj')}->{v.get('name')}"
    if t == "class_const":
        return f"{v.get('class') or '?'}::{v.get('name')}"
    return None


def _array_get(v: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
    if not v or v.get("t") != "array":
        return None
    for item in v.get("items") or []:
        k = item.get("k")
        if k and k.get("t") == "str" and str(k.get("v")).lower() == key:
            val: dict[str, Any] = item["v"]
            return val
    return None


def _str_list(v: dict[str, Any] | None) -> list[str] | None:
    if v is None:
        return None
    if v.get("t") == "str":
        return [s.strip().upper() for s in str(v["v"]).split(",") if s.strip()]
    if v.get("t") == "array":
        out = [str(i["v"]["v"]).upper() for i in v.get("items") or [] if i["v"].get("t") == "str"]
        return out or None
    if v.get("t") == "class_const":  # WP_REST_Server::READABLE etc.
        return [f"{v.get('class') or '?'}::{v.get('name')}"]
    return None


def _arg(args: list[dict[str, Any]], idx: int, named: str | None = None) -> dict[str, Any] | None:
    if named:
        for a in args:
            if a.get("named") == named:
                return a
    positional = [a for a in args if "named" not in a]
    return positional[idx] if idx < len(positional) else None


def _call_name(call: dict[str, Any]) -> str:
    return str(call.get("fallback") or call.get("name") or "").lower().lstrip("\\")


# --------------------------------------------------------------------- WordPress

_WP_HOOK_PREFIXES = [
    ("wp_ajax_nopriv_", "ajax_nopriv"),
    ("wp_ajax_", "ajax"),
    ("admin_post_nopriv_", "admin_post_nopriv"),
    ("admin_post_", "admin_post"),
]
# function -> (kind, index of capability arg, index of callback arg, index of slug arg)
_WP_ADMIN_PAGES: dict[str, tuple[int, int, int]] = {
    "add_menu_page": (2, 4, 3),
    "add_submenu_page": (3, 5, 4),
    "add_options_page": (2, 4, 3),
    "add_management_page": (2, 4, 3),
    "add_theme_page": (2, 4, 3),
    "add_plugins_page": (2, 4, 3),
    "add_users_page": (2, 4, 3),
    "add_dashboard_page": (2, 4, 3),
    "add_posts_page": (2, 4, 3),
    "add_media_page": (2, 4, 3),
    "add_pages_page": (2, 4, 3),
    "add_comments_page": (2, 4, 3),
    "add_links_page": (2, 4, 3),
}
_WP_LIFECYCLE = {
    "register_activation_hook": "activation_hook",
    "register_deactivation_hook": "deactivation_hook",
    "register_uninstall_hook": "uninstall_hook",
}


def _wp_hook(
    call: dict[str, Any], hook_fn: str, cb: dict[str, Any] | None, conf: float, prio_idx: int
) -> Registration:
    args = call.get("args") or []
    hook = value_text(_arg(args, 0))
    kind = "action" if hook_fn == "add_action" else "filter"
    name = hook
    if hook_fn == "add_action" and hook:
        for prefix, k in _WP_HOOK_PREFIXES:
            if hook.lower().startswith(prefix):
                kind, name = k, hook[len(prefix) :]
                break
    prio = _arg(args, prio_idx)
    details: dict[str, Any] = {"hook": hook}
    if prio is not None and prio.get("t") == "num":
        details["priority"] = prio.get("v")
    return Registration(
        "wordpress", kind, call["line"], call.get("fn"), name, cb, details=details, confidence=conf
    )


def wordpress_registrations(call: dict[str, Any]) -> list[Registration]:
    args = call.get("args") or []
    kind = call.get("kind")
    name = _call_name(call) if kind == "function" else str(call.get("name") or "").lower()
    out: list[Registration] = []
    if kind == "function" and not call.get("dynamic"):
        if name in ("add_action", "add_filter"):
            out.append(_wp_hook(call, name, _arg(args, 1), 1.0, 2))
        elif name == "add_shortcode":
            out.append(
                Registration(
                    "wordpress",
                    "shortcode",
                    call["line"],
                    call.get("fn"),
                    value_text(_arg(args, 0)),
                    _arg(args, 1),
                )
            )
        elif name in _WP_LIFECYCLE:
            out.append(
                Registration(
                    "wordpress",
                    _WP_LIFECYCLE[name],
                    call["line"],
                    call.get("fn"),
                    value_text(_arg(args, 0)),
                    _arg(args, 1),
                )
            )
        elif name in _WP_ADMIN_PAGES:
            cap_i, cb_i, slug_i = _WP_ADMIN_PAGES[name]
            out.append(
                Registration(
                    "wordpress",
                    "admin_page",
                    call["line"],
                    call.get("fn"),
                    value_text(_arg(args, slug_i)),
                    _arg(args, cb_i),
                    details={"function": name, "capability": value_text(_arg(args, cap_i))},
                )
            )
        elif name == "register_rest_route":
            out.extend(_wp_rest_routes(call))
    elif kind == "method" and name in ("add_action", "add_filter") and len(args) >= 3:
        # Plugin-boilerplate loader: $this->loader->add_action('hook', $component, 'method').
        comp, meth = args[1], args[2]
        if meth.get("t") == "str":
            cb = {"t": "array", "items": [{"k": None, "v": comp}, {"k": None, "v": meth}]}
            reg = _wp_hook(call, name, cb, 0.6, 3)
            reg.details["via"] = "loader_method"
            out.append(reg)
    return out


def _wp_rest_routes(call: dict[str, Any]) -> list[Registration]:
    args = call.get("args") or []
    ns = value_text(_arg(args, 0)) or "?"
    route = value_text(_arg(args, 1)) or "?"
    path = "/" + posixpath.join(ns.strip("/"), route.lstrip("/"))
    spec = _arg(args, 2)
    endpoints: list[dict[str, Any]] = []
    if spec and spec.get("t") == "array":
        items = spec.get("items") or []
        if items and all(i.get("k") is None and i["v"].get("t") == "array" for i in items):
            endpoints = [i["v"] for i in items]  # list of endpoint definitions
        else:
            endpoints = [spec]
    out: list[Registration] = []
    for ep in endpoints or [None]:  # type: ignore[list-item]
        perm = _array_get(ep, "permission_callback")
        details: dict[str, Any] = {
            "namespace": ns,
            "route": route,
            "permission_callback": value_text(perm)
            if perm and perm.get("t") != "closure"
            else ("{closure}" if perm else None),
            "permission_callback_present": perm is not None,
        }
        if perm is not None and perm.get("t") == "str" and perm.get("v") == "__return_true":
            details["permission_callback_public"] = True
        if perm is not None:
            details["_permission_value"] = perm
        if ep is None:
            details["spec_unresolved"] = True
        out.append(
            Registration(
                "wordpress",
                "rest_route",
                call["line"],
                call.get("fn"),
                path,
                _array_get(ep, "callback"),
                http_methods=_str_list(_array_get(ep, "methods")),
                details=details,
                confidence=1.0 if ep is not None else 0.5,
            )
        )
    return out


# ----------------------------------------------------------------------- Laravel

_LARAVEL_VERBS = {"get", "post", "put", "patch", "delete", "options", "any", "match"}
_LARAVEL_RESOURCES = {"resource", "apiresource"}


def laravel_registrations(call: dict[str, Any]) -> list[Registration]:
    if call.get("kind") != "static" or call.get("dynamic"):
        return []
    cls = str(call.get("class") or "").lstrip("\\")
    if cls.lower() not in ("route", "illuminate\\support\\facades\\route"):
        return []
    verb = str(call.get("name") or "").lower()
    args = call.get("args") or []
    if verb in _LARAVEL_VERBS:
        if verb == "match":
            methods = _str_list(_arg(args, 0))
            uri, action = _arg(args, 1), _arg(args, 2)
        else:
            methods = ["ANY"] if verb == "any" else [verb.upper()]
            uri, action = _arg(args, 0), _arg(args, 1)
        cb = action
        if action and action.get("t") == "str" and "@" in str(action.get("v")):
            ctl, _, meth = str(action["v"]).partition("@")
            cb = {"t": "str", "v": f"{ctl}::{meth}"}
        elif action and action.get("t") == "str" and action.get("from") == "class_const":
            cb = {"t": "str", "v": f"{action['v']}::__invoke"}  # invokable controller
        elif (
            action
            and action.get("t") == "array"
            and action.get("items")
            and any((i.get("k") or {}).get("v") in ("uses", "middleware") for i in action["items"])
        ):
            cb = _array_get(action, "uses")
        return [
            Registration(
                "laravel",
                "route",
                call["line"],
                call.get("fn"),
                value_text(uri),
                cb,
                http_methods=methods,
                details={"middleware_modelled": False},
            )
        ]
    if verb in _LARAVEL_RESOURCES:
        return [
            Registration(
                "laravel",
                "resource_route",
                call["line"],
                call.get("fn"),
                value_text(_arg(args, 0)),
                None,
                details={"controller": value_text(_arg(args, 1)), "api": verb == "apiresource"},
                confidence=0.8,
            )
        ]
    return []


# ----------------------------------------------------------------------- Symfony


def _is_route_attr(name: str) -> bool:
    n = name.lower()
    return n == "route" or n.endswith("\\route")


def symfony_registrations(
    fn: dict[str, Any], class_doc: dict[str, Any] | None
) -> list[Registration]:
    """Route attributes (#[Route]) and annotations (@Route) on controller methods."""
    if fn.get("kind") != "method":
        return []
    prefix = ""
    if class_doc:
        for a in class_doc.get("attributes") or []:
            if _is_route_attr(a["name"]):
                prefix = value_text(_arg(a["args"], 0, "path")) or ""
        for ann in class_doc.get("annotations") or []:
            if ann["name"].lower().endswith("route") and ann["text"].startswith("("):
                prefix = _annotation_path(ann["text"]) or prefix
    out: list[Registration] = []
    guards = [
        a["name"] for a in fn.get("attributes") or [] if a["name"].lower().endswith("isgranted")
    ]
    for a in fn.get("attributes") or []:
        if _is_route_attr(a["name"]):
            path = value_text(_arg(a["args"], 0, "path"))
            out.append(
                Registration(
                    "symfony",
                    "route",
                    a["line"],
                    fn["key"],
                    (prefix + (path or "")) or None,
                    None,
                    http_methods=_str_list(_arg(a["args"], 99, "methods")),
                    details={"declared_by": "attribute", "is_granted": guards or None},
                    confidence=1.0 if "symfony" in a["name"].lower() else 0.7,
                    callback_fn_key=fn["key"],
                )
            )
    for ann in fn.get("annotations") or []:
        is_route = ann["name"].lower() in _ROUTE_ANNOTATIONS
        if is_route and ann["text"].startswith("("):
            out.append(
                Registration(
                    "symfony",
                    "route",
                    fn["start"],
                    fn["key"],
                    prefix + (_annotation_path(ann["text"]) or ""),
                    None,
                    details={"declared_by": "annotation", "annotation": ann["text"][:300]},
                    confidence=0.8,
                    callback_fn_key=fn["key"],
                )
            )
    return out


_ROUTE_ANNOTATIONS = ("route", "symfony\\component\\routing\\annotation\\route")


def _annotation_path(text: str) -> str | None:
    # @Route("/path", name="x") -> /path
    q = text.find('"')
    if q < 0:
        return None
    end = text.find('"', q + 1)
    return text[q + 1 : end] if end > q else None


# ------------------------------------------------------------------------ Drupal


def drupal_registrations(fn: dict[str, Any], rel_path: str) -> list[Registration]:
    """Procedural hook implementations in ``<module>.module``: ``<module>_<hook>()``."""
    if fn.get("kind") != "function" or not rel_path.endswith((".module", ".install", ".theme")):
        return []
    module = posixpath.basename(rel_path).rsplit(".", 1)[0]
    name = str(fn.get("name") or "")
    if not name.lower().startswith(module.lower() + "_"):
        return []
    hook = name[len(module) + 1 :]
    return [
        Registration(
            "drupal",
            "hook_implementation",
            fn["start"],
            fn["key"],
            f"hook_{hook}",
            None,
            details={"module": module},
            confidence=0.6,
            callback_fn_key=fn["key"],
        )
    ]


# --------------------------------------------------------------------- detection


_WP_SIGNAL_FUNCS = {
    "add_action",
    "add_filter",
    "register_rest_route",
    "add_shortcode",
    "wp_enqueue_script",
    "wp_enqueue_style",
    "get_option",
    "update_option",
    "current_user_can",
    "wp_verify_nonce",
    "check_ajax_referer",
    "check_admin_referer",
    "wp_die",
    "esc_html",
    "esc_attr",
    "__",
    "sanitize_text_field",
    "wp_send_json",
    "wp_send_json_success",
    "register_post_type",
    "get_post_meta",
    "plugin_dir_path",
    "plugin_dir_url",
    "add_menu_page",
    "wp_nonce_field",
}


@dataclass
class FrameworkSignals:
    counts: Counter[str] = field(default_factory=Counter)

    def observe_call(self, call: dict[str, Any]) -> None:
        if (
            call.get("kind") == "function"
            and not call.get("dynamic")
            and _call_name(call) in _WP_SIGNAL_FUNCS
        ):
            self.counts["wordpress:api_call"] += 1
        cls = str(call.get("class") or "").lstrip("\\").lower()
        for prefix, fw in (
            ("illuminate\\", "laravel"),
            ("symfony\\", "symfony"),
            ("drupal\\", "drupal"),
            ("magento\\", "magento"),
        ):
            if cls.startswith(prefix):
                self.counts[f"{fw}:class_use"] += 1
        if cls in ("route", "illuminate\\support\\facades\\route"):
            self.counts["laravel:route_facade"] += 1

    def observe_file(self, doc: dict[str, Any]) -> None:
        for u in doc.get("uses") or []:
            n = str(u.get("name", "")).lower()
            for prefix, fw in (
                ("illuminate\\", "laravel"),
                ("symfony\\", "symfony"),
                ("drupal\\", "drupal"),
                ("magento\\", "magento"),
            ):
                if n.startswith(prefix):
                    self.counts[f"{fw}:import"] += 1
        for c in doc.get("classes") or []:
            for parent in (c.get("extends") or []) + (c.get("implements") or []):
                p = str(parent).lower()
                if p.startswith("illuminate\\"):
                    self.counts["laravel:extends"] += 1
                elif p.startswith("symfony\\"):
                    self.counts["symfony:extends"] += 1
                elif p.startswith("drupal\\"):
                    self.counts["drupal:extends"] += 1
                elif p.startswith("magento\\"):
                    self.counts["magento:extends"] += 1
                elif p in ("wp_widget", "wp_list_table", "wp_rest_controller", "walker"):
                    self.counts["wordpress:extends"] += 1

    def observe_registration(self, reg: Registration) -> None:
        self.counts[f"{reg.framework}:registration"] += 1


_WEIGHTS = {
    "api_call": 1,
    "import": 2,
    "class_use": 1,
    "extends": 5,
    "registration": 3,
    "route_facade": 3,
}


def detect(
    signals: FrameworkSignals, manifest_framework: str | None, rel_paths: list[str]
) -> list[dict[str, Any]]:
    """Score each framework from AST evidence plus the M1 manifest hint. Sorted, best first."""
    scores: dict[str, dict[str, Any]] = {}

    def add(fw: str, kind: str, count: int, weight: int) -> None:
        if count <= 0:
            return
        entry = scores.setdefault(fw, {"framework": fw, "score": 0, "evidence": []})
        entry["score"] += count * weight
        entry["evidence"].append({"kind": kind, "count": count})

    for key, count in signals.counts.items():
        fw, _, kind = key.partition(":")
        add(fw, kind, count, _WEIGHTS.get(kind, 1))
    if manifest_framework:
        base = manifest_framework.split("-")[0]
        add(base, f"manifest:{manifest_framework}", 1, 25)
    paths = set(rel_paths)
    if "wp-includes/version.php" in paths:
        add("wordpress", "core:wp-includes/version.php", 1, 50)
    if any(p.endswith(".module") for p in paths):
        add("drupal", "file:.module", sum(p.endswith(".module") for p in paths), 5)
    if "registration.php" in paths and signals.counts.get("magento:import"):
        add("magento", "file:registration.php", 1, 10)
    result = sorted(scores.values(), key=lambda e: -int(e["score"]))
    for e in result:
        e["confidence"] = "high" if e["score"] >= 25 else ("medium" if e["score"] >= 8 else "low")
    return result


def resolve_registration_callback(
    reg: Registration, symbols: SymbolTable, rel_path: str
) -> tuple[str | None, Resolution | None]:
    if reg.callback_value is None:
        return None, None
    return symbols.resolve_callable(reg.callback_value, rel_path)
