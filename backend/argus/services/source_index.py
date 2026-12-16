"""Read-side queries over the source index (search, call graph traversal)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from argus.models import (
    CallGraphEdge,
    CallTarget,
    FrameworkRegistration,
    SourceFile,
    SourceFunction,
)
from argus.schemas.source import (
    CallSiteOut,
    GraphEdge,
    GraphNode,
    ReachabilityOut,
    RegistrationOut,
)

MAX_GRAPH_NODES = 400


def like_pattern(q: str) -> str:
    """Case-insensitive substring pattern with LIKE wildcards escaped."""
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def call_sites_query() -> Any:
    caller = aliased(SourceFunction)
    return (
        select(CallGraphEdge, SourceFile.path, caller.fqn)
        .join(SourceFile, SourceFile.id == CallGraphEdge.file_id)
        .outerjoin(caller, caller.id == CallGraphEdge.caller_function_id)
    )


def call_site_out(row: Any) -> CallSiteOut:
    edge, path, caller_fqn = row
    out = CallSiteOut.model_validate(edge)
    out.file_path = path
    out.caller_fqn = caller_fqn
    return out


def registrations_query() -> Any:
    return select(FrameworkRegistration, SourceFile.path).join(
        SourceFile, SourceFile.id == FrameworkRegistration.file_id
    )


def registration_out(row: Any) -> RegistrationOut:
    reg, path = row
    out = RegistrationOut.model_validate(reg)
    out.file_path = path
    return out


def _fn_node(fn: SourceFunction, path: str | None, depth: int) -> GraphNode:
    return GraphNode(
        id=str(fn.id),
        function_id=fn.id,
        label=fn.fqn,
        kind=fn.kind.value,
        depth=depth,
        file_path=path,
        line=fn.start_line,
    )


def reachability(
    db: Session,
    root: SourceFunction,
    *,
    direction: str,
    max_depth: int,
    min_confidence: float,
) -> ReachabilityOut:
    """Bounded breadth-first walk of the call graph from ``root``.

    ``callees``: what the function may call, including unresolved/external call targets
    as leaf nodes (they are often the sensitive operations). ``callers``: who may call
    it, plus the framework entry points (routes, hooks, AJAX/REST handlers) whose callback
    is the function or one of its transitive callers.
    """
    paths = dict(
        db.execute(
            select(SourceFile.id, SourceFile.path).where(
                SourceFile.repository_version_id == root.repository_version_id
            )
        ).all()
    )
    nodes: dict[str, GraphNode] = {str(root.id): _fn_node(root, paths.get(root.file_id), 0)}
    edges: list[GraphEdge] = []
    frontier: set[uuid.UUID] = {root.id}
    visited: set[uuid.UUID] = {root.id}
    truncated = False
    for depth in range(1, max_depth + 1):
        if not frontier:
            break
        if direction == "callees":
            q = select(CallGraphEdge).where(
                CallGraphEdge.caller_function_id.in_(frontier),
                or_(
                    CallGraphEdge.confidence >= min_confidence,
                    CallGraphEdge.target != CallTarget.PROJECT,
                ),
            )
        else:
            q = select(CallGraphEdge).where(
                CallGraphEdge.callee_function_id.in_(frontier),
                CallGraphEdge.confidence >= min_confidence,
            )
        rows = list(db.scalars(q.order_by(CallGraphEdge.line)))
        next_ids: set[uuid.UUID] = set()
        for e in rows:
            if direction == "callees":
                src = str(e.caller_function_id)
                if e.callee_function_id is not None:
                    tgt = str(e.callee_function_id)
                    if e.callee_function_id not in visited:
                        next_ids.add(e.callee_function_id)
                else:
                    label = e.callee_fqn or e.callee_name or "<dynamic>"
                    tgt = f"{e.target.value}:{label.lower()}"
                    if tgt not in nodes:
                        nodes[tgt] = GraphNode(
                            id=tgt, function_id=None, label=label, kind=e.target.value, depth=depth
                        )
            else:
                tgt = str(e.callee_function_id)
                if e.caller_function_id is not None:
                    src = str(e.caller_function_id)
                    if e.caller_function_id not in visited:
                        next_ids.add(e.caller_function_id)
                else:
                    src = f"file:{e.file_id}"
                    if src not in nodes:
                        nodes[src] = GraphNode(
                            id=src,
                            function_id=None,
                            label=f"(file scope) {paths.get(e.file_id, '?')}",
                            kind="file_scope",
                            depth=depth,
                            file_path=paths.get(e.file_id),
                        )
            edges.append(
                GraphEdge(
                    source=src,
                    target=tgt,
                    kind=e.call_kind.value,
                    line=e.line,
                    confidence=e.confidence,
                    resolution=e.resolution,
                )
            )
        if len(visited) + len(next_ids) > MAX_GRAPH_NODES:
            next_ids = set(list(next_ids)[: max(0, MAX_GRAPH_NODES - len(visited))])
            truncated = True
        if next_ids:
            for fn in db.scalars(select(SourceFunction).where(SourceFunction.id.in_(next_ids))):
                nodes[str(fn.id)] = _fn_node(fn, paths.get(fn.file_id), depth)
        visited |= next_ids
        frontier = next_ids
        if truncated:
            break
    else:
        truncated = truncated or bool(frontier)
    # Drop edges whose endpoint was cut by the node limit.
    edges = [e for e in edges if e.source in nodes and e.target in nodes]
    entry_points: list[RegistrationOut] = []
    if direction == "callers":
        entry_points = [
            registration_out(r)
            for r in db.execute(
                registrations_query()
                .where(FrameworkRegistration.callback_function_id.in_(visited))
                .order_by(FrameworkRegistration.framework, FrameworkRegistration.kind)
            ).all()
        ]
    return ReachabilityOut(
        root=root.id,
        direction=direction,
        max_depth=max_depth,
        min_confidence=min_confidence,
        truncated=truncated,
        nodes=list(nodes.values()),
        edges=edges,
        entry_points=entry_points,
    )


def count(db: Session, q: Any) -> int:
    return db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0
