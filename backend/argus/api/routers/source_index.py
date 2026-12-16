"""Source index API: start indexing, then browse and search the structured code index."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from argus.api.deps import JobDispatcher, get_db, get_dispatcher, settings_dep
from argus.core.config import Settings
from argus.models import (
    CallGraphEdge,
    CallKind,
    CallTarget,
    ClassKind,
    ComposerDependency,
    FrameworkRegistration,
    FunctionKind,
    JobStatus,
    ParseStatus,
    Repository,
    RepositoryVersion,
    SourceClass,
    SourceFile,
    SourceFunction,
    SourceGlobalUse,
    SourceInclude,
    SourceIndex,
)
from argus.schemas.api import JobOut, Page
from argus.schemas.source import (
    CallSiteOut,
    ClassDetailOut,
    ClassOut,
    DependencyOut,
    FileDetailOut,
    FunctionDetailOut,
    FunctionOut,
    GlobalUseOut,
    IncludeOut,
    ReachabilityOut,
    RegistrationOut,
    SearchOut,
    SourceFileOut,
    SourceIndexListItem,
    SourceIndexOut,
)
from argus.services import jobs as job_svc
from argus.services import source_index as svc
from argus.services.indexing import IndexingNotPossible, queue_index_job

router = APIRouter(tags=["source index"])

MAX_CONTENT_BYTES = 2 * 1024**2


def _version_or_404(db: Session, version_id: uuid.UUID) -> RepositoryVersion:
    v = db.get(RepositoryVersion, version_id)
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository version not found")
    return v


def _get_or_404[T](db: Session, model: type[T], obj_id: uuid.UUID, what: str) -> T:
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")
    return obj


def _class_out(c: SourceClass, path: str | None) -> ClassOut:
    out = ClassOut.model_validate(c)
    out.file_path = path
    return out


def _fn_out(f: SourceFunction, path: str | None) -> FunctionOut:
    out = FunctionOut.model_validate(f)
    out.file_path = path
    return out


# ------------------------------------------------------------------ indexing


@router.post(
    "/repository-versions/{version_id}/index",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Build (or rebuild) the PHP source index of an ingested version",
)
def start_indexing(
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
    dispatcher: JobDispatcher = Depends(get_dispatcher),
) -> JobOut:
    version = _version_or_404(db, version_id)
    try:
        job = queue_index_job(db, version, dispatcher)
    except IndexingNotPossible as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if (
        job.status == JobStatus.FAILED
        and job.error_message
        and "Could not queue" in (job.error_message)
    ):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Job queue unavailable; the job was recorded as failed",
        )
    return JobOut.model_validate(job_svc.get_job(db, job.id))


@router.get(
    "/repository-versions/{version_id}/index",
    response_model=SourceIndexOut,
    summary="Index status, statistics and detected frameworks",
)
def get_index(version_id: uuid.UUID, db: Session = Depends(get_db)) -> SourceIndex:
    _version_or_404(db, version_id)
    idx = db.scalar(select(SourceIndex).where(SourceIndex.repository_version_id == version_id))
    if idx is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This version has not been indexed")
    return idx


@router.get(
    "/source-indexes",
    response_model=Page[SourceIndexListItem],
    summary="All source indexes (newest first), with their repository and commit",
)
def list_indexes(
    project_id: uuid.UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[SourceIndexListItem]:
    query = (
        select(SourceIndex, RepositoryVersion, Repository)
        .join(RepositoryVersion, RepositoryVersion.id == SourceIndex.repository_version_id)
        .join(Repository, Repository.id == RepositoryVersion.repository_id)
    )
    if project_id:
        query = query.where(Repository.project_id == project_id)
    total = svc.count(db, query)
    items = []
    for idx, v, r in db.execute(
        query.order_by(SourceIndex.created_at.desc()).limit(limit).offset(offset)
    ).all():
        base = SourceIndexOut.model_validate(idx).model_dump()
        items.append(
            SourceIndexListItem(
                **base,
                project_id=r.project_id,
                repository_id=r.id,
                repository_name=r.name,
                repository_owner=r.owner,
                commit_sha=v.commit_sha,
                requested_ref=v.requested_ref,
            )
        )
    return Page(items=items, total=total, limit=limit, offset=offset)


# --------------------------------------------------------------------- files


@router.get(
    "/repository-versions/{version_id}/files",
    response_model=Page[SourceFileOut],
    summary="List indexed PHP files",
)
def list_files(
    version_id: uuid.UUID,
    q: str | None = Query(None, max_length=500, description="Path substring"),
    parse_status: ParseStatus | None = None,
    include_vendor: bool = True,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[SourceFileOut]:
    _version_or_404(db, version_id)
    query = select(SourceFile).where(SourceFile.repository_version_id == version_id)
    if q:
        query = query.where(SourceFile.path.ilike(svc.like_pattern(q), escape="\\"))
    if parse_status:
        query = query.where(SourceFile.parse_status == parse_status)
    if not include_vendor:
        query = query.where(SourceFile.is_vendor.is_(False))
    total = svc.count(db, query)
    rows = db.scalars(query.order_by(SourceFile.path).limit(limit).offset(offset))
    return Page(
        items=[SourceFileOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/source-files/{file_id}",
    response_model=FileDetailOut,
    summary="A file's symbols, includes, inputs and entry points",
)
def get_file(file_id: uuid.UUID, db: Session = Depends(get_db)) -> FileDetailOut:
    f = _get_or_404(db, SourceFile, file_id, "Source file")
    target = aliased(SourceFile)
    includes = []
    for inc, tpath in db.execute(
        select(SourceInclude, target.path)
        .outerjoin(target, target.id == SourceInclude.resolved_file_id)
        .where(SourceInclude.file_id == f.id)
        .order_by(SourceInclude.line)
    ).all():
        o = IncludeOut.model_validate(inc)
        o.file_path, o.resolved_path = f.path, tpath
        includes.append(o)
    included_by = []
    for inc, spath in db.execute(
        select(SourceInclude, SourceFile.path)
        .join(SourceFile, SourceFile.id == SourceInclude.file_id)
        .where(SourceInclude.resolved_file_id == f.id)
        .order_by(SourceFile.path, SourceInclude.line)
    ).all():
        o = IncludeOut.model_validate(inc)
        o.file_path, o.resolved_path = spath, f.path
        included_by.append(o)
    fn_alias = aliased(SourceFunction)
    globals_ = []
    for g, fqn in db.execute(
        select(SourceGlobalUse, fn_alias.fqn)
        .outerjoin(fn_alias, fn_alias.id == SourceGlobalUse.function_id)
        .where(SourceGlobalUse.file_id == f.id)
        .order_by(SourceGlobalUse.line)
    ).all():
        gu = GlobalUseOut.model_validate(g)
        gu.file_path, gu.function_fqn = f.path, fqn
        globals_.append(gu)
    return FileDetailOut(
        file=SourceFileOut.model_validate(f),
        imports=f.imports,
        classes=[
            _class_out(c, f.path)
            for c in db.scalars(
                select(SourceClass)
                .where(SourceClass.file_id == f.id)
                .order_by(SourceClass.start_line)
            )
        ],
        functions=[
            _fn_out(fn, f.path)
            for fn in db.scalars(
                select(SourceFunction)
                .where(SourceFunction.file_id == f.id)
                .order_by(SourceFunction.start_line)
            )
        ],
        includes=includes,
        included_by=included_by,
        registrations=[
            svc.registration_out(r)
            for r in db.execute(
                svc.registrations_query()
                .where(FrameworkRegistration.file_id == f.id)
                .order_by(FrameworkRegistration.line)
            ).all()
        ],
        globals=globals_,
    )


@router.get(
    "/source-files/{file_id}/content",
    response_class=PlainTextResponse,
    summary="Raw source text of an indexed file (from the immutable snapshot)",
)
def get_file_content(
    file_id: uuid.UUID,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> PlainTextResponse:
    f = _get_or_404(db, SourceFile, file_id, "Source file")
    version = db.get(RepositoryVersion, f.repository_version_id)
    if version is None or not version.storage_path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Snapshot not available")
    storage = settings.storage_root.resolve()
    root = (storage / version.storage_path).resolve()
    path = (root / f.path).resolve()
    # Paths come from our own index, but check anyway: never serve outside the snapshot.
    if not root.is_relative_to(storage) or not path.is_relative_to(root):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not available")
    if not path.is_file() or path.is_symlink():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File no longer present in snapshot")
    with path.open("rb") as fh:
        data = fh.read(MAX_CONTENT_BYTES + 1)
    truncated = len(data) > MAX_CONTENT_BYTES
    text = data[:MAX_CONTENT_BYTES].decode("utf-8", errors="replace")
    return PlainTextResponse(
        text,
        headers={
            "x-argus-truncated": "true" if truncated else "false",
            "x-content-type-options": "nosniff",
            "content-security-policy": "default-src 'none'",
        },
    )


# ------------------------------------------------------------------- symbols


@router.get(
    "/repository-versions/{version_id}/classes",
    response_model=Page[ClassOut],
    summary="Search classes, interfaces, traits and enums",
)
def list_classes(
    version_id: uuid.UUID,
    q: str | None = Query(None, max_length=500, description="Name or FQN substring"),
    kind: ClassKind | None = None,
    include_vendor: bool = True,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[ClassOut]:
    _version_or_404(db, version_id)
    query = (
        select(SourceClass, SourceFile.path)
        .join(SourceFile, SourceFile.id == SourceClass.file_id)
        .where(SourceClass.repository_version_id == version_id)
    )
    if q:
        query = query.where(SourceClass.fqn.ilike(svc.like_pattern(q), escape="\\"))
    if kind:
        query = query.where(SourceClass.kind == kind)
    if not include_vendor:
        query = query.where(SourceFile.is_vendor.is_(False))
    total = svc.count(db, query)
    rows = db.execute(query.order_by(SourceClass.fqn).limit(limit).offset(offset)).all()
    return Page(items=[_class_out(c, p) for c, p in rows], total=total, limit=limit, offset=offset)


@router.get(
    "/source-classes/{class_id}",
    response_model=ClassDetailOut,
    summary="Class detail: methods, parents and subclasses in this version",
)
def get_class(class_id: uuid.UUID, db: Session = Depends(get_db)) -> ClassDetailOut:
    c = _get_or_404(db, SourceClass, class_id, "Class")
    paths = dict(
        db.execute(
            select(SourceFile.id, SourceFile.path).where(
                SourceFile.repository_version_id == c.repository_version_id
            )
        ).all()
    )
    vid = c.repository_version_id
    parent_names = [n.lower() for n in [*c.extends, *c.implements, *c.traits]]
    parents = (
        list(
            db.scalars(
                select(SourceClass).where(
                    SourceClass.repository_version_id == vid,
                    func.lower(SourceClass.fqn).in_(parent_names),
                )
            )
        )
        if parent_names
        else []
    )
    fqn_l = c.fqn.lower()
    children = [
        ch
        for ch in db.scalars(
            select(SourceClass).where(
                SourceClass.repository_version_id == vid,
                or_(
                    SourceClass.extends.contains([c.fqn]),
                    SourceClass.implements.contains([c.fqn]),
                    SourceClass.traits.contains([c.fqn]),
                ),
            )
        )
        if fqn_l in [n.lower() for n in [*ch.extends, *ch.implements, *ch.traits]]
    ]
    return ClassDetailOut(
        cls=_class_out(c, paths.get(c.file_id)),
        attributes=c.attributes,
        annotations=c.annotations,
        properties=c.properties,
        methods=[
            _fn_out(m, paths.get(m.file_id))
            for m in db.scalars(
                select(SourceFunction)
                .where(SourceFunction.class_id == c.id)
                .order_by(SourceFunction.start_line)
            )
        ],
        parents=[_class_out(p, paths.get(p.file_id)) for p in parents],
        children=[_class_out(ch, paths.get(ch.file_id)) for ch in children],
    )


@router.get(
    "/repository-versions/{version_id}/functions",
    response_model=Page[FunctionOut],
    summary="Search functions and methods",
)
def list_functions(
    version_id: uuid.UUID,
    q: str | None = Query(None, max_length=500, description="Name or FQN substring"),
    kind: FunctionKind | None = None,
    include_closures: bool = False,
    reads_superglobals: bool | None = Query(
        None, description="Only functions that read $_GET/$_POST/... directly"
    ),
    include_vendor: bool = True,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[FunctionOut]:
    _version_or_404(db, version_id)
    query = (
        select(SourceFunction, SourceFile.path)
        .join(SourceFile, SourceFile.id == SourceFunction.file_id)
        .where(SourceFunction.repository_version_id == version_id)
    )
    if q:
        query = query.where(SourceFunction.fqn.ilike(svc.like_pattern(q), escape="\\"))
    if kind:
        query = query.where(SourceFunction.kind == kind)
    elif not include_closures:
        query = query.where(SourceFunction.kind.in_([FunctionKind.FUNCTION, FunctionKind.METHOD]))
    if reads_superglobals is True:
        query = query.where(SourceFunction.superglobal_reads > 0)
    elif reads_superglobals is False:
        query = query.where(SourceFunction.superglobal_reads == 0)
    if not include_vendor:
        query = query.where(SourceFile.is_vendor.is_(False))
    total = svc.count(db, query)
    rows = db.execute(query.order_by(SourceFunction.fqn).limit(limit).offset(offset)).all()
    return Page(items=[_fn_out(f, p) for f, p in rows], total=total, limit=limit, offset=offset)


@router.get(
    "/source-functions/{function_id}",
    response_model=FunctionDetailOut,
    summary="Function detail: callers, callees, entry points and inputs",
)
def get_function(function_id: uuid.UUID, db: Session = Depends(get_db)) -> FunctionDetailOut:
    fn = _get_or_404(db, SourceFunction, function_id, "Function")
    path = db.scalar(select(SourceFile.path).where(SourceFile.id == fn.file_id))
    callers = [
        svc.call_site_out(r)
        for r in db.execute(
            svc.call_sites_query()
            .where(CallGraphEdge.callee_function_id == fn.id)
            .order_by(SourceFile.path, CallGraphEdge.line)
            .limit(500)
        ).all()
    ]
    callees = [
        svc.call_site_out(r)
        for r in db.execute(
            svc.call_sites_query()
            .where(CallGraphEdge.caller_function_id == fn.id)
            .order_by(CallGraphEdge.line)
            .limit(1000)
        ).all()
    ]
    globals_ = []
    for g in db.scalars(
        select(SourceGlobalUse)
        .where(SourceGlobalUse.function_id == fn.id)
        .order_by(SourceGlobalUse.line)
    ):
        o = GlobalUseOut.model_validate(g)
        o.file_path, o.function_fqn = path, fn.fqn
        globals_.append(o)
    return FunctionDetailOut(
        function=_fn_out(fn, path),
        attributes=fn.attributes,
        annotations=fn.annotations,
        callers=callers,
        callees=callees,
        entry_points=[
            svc.registration_out(r)
            for r in db.execute(
                svc.registrations_query().where(FrameworkRegistration.callback_function_id == fn.id)
            ).all()
        ],
        registered_here=[
            svc.registration_out(r)
            for r in db.execute(
                svc.registrations_query()
                .where(FrameworkRegistration.function_id == fn.id)
                .order_by(FrameworkRegistration.line)
            ).all()
        ],
        globals=globals_,
        closures=[
            _fn_out(c, path)
            for c in db.scalars(
                select(SourceFunction)
                .where(SourceFunction.parent_function_id == fn.id)
                .order_by(SourceFunction.start_line)
            )
        ],
    )


@router.get(
    "/source-functions/{function_id}/reachability",
    response_model=ReachabilityOut,
    summary="Bounded call-graph walk: what it may reach, or who (and which entry points) "
    "may reach it",
)
def function_reachability(
    function_id: uuid.UUID,
    direction: Literal["callees", "callers"] = "callees",
    depth: int = Query(3, ge=1, le=10),
    min_confidence: float = Query(
        0.5, ge=0, le=1, description="Ignore inferred project edges below this confidence"
    ),
    db: Session = Depends(get_db),
) -> ReachabilityOut:
    fn = _get_or_404(db, SourceFunction, function_id, "Function")
    return svc.reachability(
        db, fn, direction=direction, max_depth=depth, min_confidence=min_confidence
    )


# ------------------------------------------------------------- relationships


@router.get(
    "/repository-versions/{version_id}/calls",
    response_model=Page[CallSiteOut],
    summary="Find call sites (e.g. every call to `unserialize` or `$wpdb->query`)",
)
def list_calls(
    version_id: uuid.UUID,
    callee: str | None = Query(
        None, max_length=500, description="Exact callee name (case-insensitive), e.g. unserialize"
    ),
    q: str | None = Query(None, max_length=500, description="Substring of callee name or FQN"),
    target: CallTarget | None = None,
    call_kind: CallKind | None = None,
    min_confidence: float | None = Query(None, ge=0, le=1),
    include_vendor: bool = True,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[CallSiteOut]:
    _version_or_404(db, version_id)
    query = svc.call_sites_query().where(CallGraphEdge.repository_version_id == version_id)
    if callee:
        name = callee.lower().lstrip("\\")
        query = query.where(
            or_(
                CallGraphEdge.callee_name.ilike(name.replace("\\", "\\\\"), escape="\\"),
                CallGraphEdge.callee_fqn.ilike(name.replace("\\", "\\\\"), escape="\\"),
            )
        )
    if q:
        pat = svc.like_pattern(q)
        query = query.where(
            or_(
                CallGraphEdge.callee_name.ilike(pat, escape="\\"),
                CallGraphEdge.callee_fqn.ilike(pat, escape="\\"),
            )
        )
    if target:
        query = query.where(CallGraphEdge.target == target)
    if call_kind:
        query = query.where(CallGraphEdge.call_kind == call_kind)
    if min_confidence is not None:
        query = query.where(CallGraphEdge.confidence >= min_confidence)
    if not include_vendor:
        query = query.where(SourceFile.is_vendor.is_(False))
    total = svc.count(db, query)
    rows = db.execute(
        query.order_by(SourceFile.path, CallGraphEdge.line).limit(limit).offset(offset)
    ).all()
    return Page(items=[svc.call_site_out(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get(
    "/repository-versions/{version_id}/entry-points",
    response_model=Page[RegistrationOut],
    summary="Framework entry points: hooks, AJAX/REST handlers, routes, shortcodes, ...",
)
def list_entry_points(
    version_id: uuid.UUID,
    framework: str | None = Query(None, max_length=32),
    kind: str | None = Query(None, max_length=48),
    q: str | None = Query(None, max_length=500, description="Substring of name or callback"),
    include_vendor: bool = True,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[RegistrationOut]:
    _version_or_404(db, version_id)
    query = svc.registrations_query().where(
        FrameworkRegistration.repository_version_id == version_id
    )
    if framework:
        query = query.where(FrameworkRegistration.framework == framework)
    if kind:
        query = query.where(FrameworkRegistration.kind == kind)
    if q:
        pat = svc.like_pattern(q)
        query = query.where(
            or_(
                FrameworkRegistration.name.ilike(pat, escape="\\"),
                FrameworkRegistration.callback.ilike(pat, escape="\\"),
            )
        )
    if not include_vendor:
        query = query.where(SourceFile.is_vendor.is_(False))
    total = svc.count(db, query)
    rows = db.execute(
        query.order_by(
            FrameworkRegistration.framework,
            FrameworkRegistration.kind,
            SourceFile.path,
            FrameworkRegistration.line,
        )
        .limit(limit)
        .offset(offset)
    ).all()
    return Page(
        items=[svc.registration_out(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.get(
    "/repository-versions/{version_id}/inputs",
    response_model=Page[GlobalUseOut],
    summary="Superglobal reads ($_GET, $_POST, ...) and `global` statements",
)
def list_inputs(
    version_id: uuid.UUID,
    name: str | None = Query(None, max_length=64, description="e.g. $_GET"),
    kind: Literal["superglobal", "global"] | None = None,
    include_vendor: bool = True,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Page[GlobalUseOut]:
    _version_or_404(db, version_id)
    fn_alias = aliased(SourceFunction)
    query = (
        select(SourceGlobalUse, SourceFile.path, fn_alias.fqn)
        .join(SourceFile, SourceFile.id == SourceGlobalUse.file_id)
        .outerjoin(fn_alias, fn_alias.id == SourceGlobalUse.function_id)
        .where(SourceGlobalUse.repository_version_id == version_id)
    )
    if name:
        query = query.where(SourceGlobalUse.name == ("$" + name.lstrip("$")))
    if kind:
        query = query.where(SourceGlobalUse.kind == kind)
    if not include_vendor:
        query = query.where(SourceFile.is_vendor.is_(False))
    total = svc.count(db, query)
    items = []
    for g, path, fqn in db.execute(
        query.order_by(SourceFile.path, SourceGlobalUse.line).limit(limit).offset(offset)
    ).all():
        o = GlobalUseOut.model_validate(g)
        o.file_path, o.function_fqn = path, fqn
        items.append(o)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/repository-versions/{version_id}/dependencies",
    response_model=list[DependencyOut],
    summary="Composer dependencies (composer.json constraints + composer.lock versions)",
)
def list_dependencies(
    version_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[ComposerDependency]:
    _version_or_404(db, version_id)
    return list(
        db.scalars(
            select(ComposerDependency)
            .where(ComposerDependency.repository_version_id == version_id)
            .order_by(ComposerDependency.is_dev, ComposerDependency.name)
        )
    )


@router.get(
    "/repository-versions/{version_id}/search",
    response_model=SearchOut,
    summary="Search files, classes and functions by name; count matching call sites",
)
def search(
    version_id: uuid.UUID,
    q: str = Query(..., min_length=2, max_length=500),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> SearchOut:
    _version_or_404(db, version_id)
    pat = svc.like_pattern(q)
    files = db.scalars(
        select(SourceFile)
        .where(
            SourceFile.repository_version_id == version_id,
            SourceFile.path.ilike(pat, escape="\\"),
        )
        .order_by(SourceFile.path)
        .limit(limit)
    )
    classes = db.execute(
        select(SourceClass, SourceFile.path)
        .join(SourceFile, SourceFile.id == SourceClass.file_id)
        .where(
            SourceClass.repository_version_id == version_id,
            SourceClass.fqn.ilike(pat, escape="\\"),
        )
        .order_by(SourceClass.fqn)
        .limit(limit)
    ).all()
    functions = db.execute(
        select(SourceFunction, SourceFile.path)
        .join(SourceFile, SourceFile.id == SourceFunction.file_id)
        .where(
            SourceFunction.repository_version_id == version_id,
            SourceFunction.kind.in_([FunctionKind.FUNCTION, FunctionKind.METHOD]),
            SourceFunction.fqn.ilike(pat, escape="\\"),
        )
        .order_by(SourceFunction.fqn)
        .limit(limit)
    ).all()
    calls = svc.count(
        db,
        select(CallGraphEdge.id).where(
            CallGraphEdge.repository_version_id == version_id,
            or_(
                CallGraphEdge.callee_name.ilike(pat, escape="\\"),
                CallGraphEdge.callee_fqn.ilike(pat, escape="\\"),
            ),
        ),
    )
    return SearchOut(
        query=q,
        files=[SourceFileOut.model_validate(f) for f in files],
        classes=[_class_out(c, p) for c, p in classes],
        functions=[_fn_out(f, p) for f, p in functions],
        call_sites=calls,
    )
