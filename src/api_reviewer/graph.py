"""API design reviewer: an OpenAPI spec in, a scored, prioritized review out.

Seven independent checks run in parallel (LangGraph `Send`), their findings are merged, sorted so
the output is stable, and scored. Each check is a small, testable function.
"""
from __future__ import annotations

import operator
import re
from collections.abc import Callable, Iterator
from typing import Annotated, Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from pydantic import BaseModel

from .llm import ask_json

HTTP = {"get", "post", "put", "patch", "delete"}
VERBS = {"get", "create", "delete", "update", "fetch", "remove", "add", "set", "list"}
PENALTY = {"high": 15, "medium": 7, "low": 2}
PAGE_PARAMS = {"limit", "page", "cursor", "page_size", "per_page", "offset"}
MAX_PATHS = 2000


class Finding(BaseModel):
    check: str
    severity: str  # high | medium | low
    where: str
    message: str


def resolve(spec: dict[str, Any], node: Any) -> dict[str, Any]:
    """Follow local `$ref` links (#/components/...). External references are ignored on purpose."""
    for _ in range(10):  # a loop of references must not hang the review
        if not (isinstance(node, dict) and "$ref" in node):
            break
        ref = str(node["$ref"])
        if not ref.startswith("#/"):
            return {}
        cur: Any = spec
        for part in ref[2:].split("/"):
            cur = cur.get(part.replace("~1", "/").replace("~0", "~"), {}) if isinstance(cur, dict) else {}
        node = cur
    else:
        return {}  # still a reference after 10 hops: it loops
    return node if isinstance(node, dict) else {}


def _ops(spec: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any]]]:
    for path, item in spec.get("paths", {}).items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method in HTTP and isinstance(op, dict):
                yield path, method, op


def _params(spec: dict[str, Any], path: str, op: dict[str, Any]) -> list[dict[str, Any]]:
    item = spec["paths"][path]
    raw = [*item.get("parameters", []), *op.get("parameters", [])]
    return [p for p in (resolve(spec, r) for r in raw) if p]


def check_naming(spec: dict[str, Any]) -> list[Finding]:
    out = []
    for path in spec.get("paths", {}):
        for seg in [s for s in path.split("/") if s and not s.startswith("{")]:
            if seg.lower() in VERBS or re.match(r"^(get|create|delete|update|fetch)[A-Z_]", seg):
                msg = f"'{seg}' is a verb. Name the thing (a noun) and let the HTTP method be the verb."
                out.append(Finding(check="naming", severity="medium", where=path, message=msg))
            elif seg != seg.lower() or "_" in seg:
                out.append(Finding(check="naming", severity="low", where=path,
                                   message=f"'{seg}' should be lowercase with hyphens."))
    return out


def check_versioning(spec: dict[str, Any]) -> list[Finding]:
    urls = [s.get("url", "") for s in spec.get("servers", []) if isinstance(s, dict)]
    paths = list(spec.get("paths", {}))
    if any(re.search(r"/v\d+", u) for u in urls) or (paths and all(re.match(r"^/v\d+", p) for p in paths)):
        return []
    return [Finding(check="versioning", severity="high", where="servers/paths",
                    message="No version in the URL (for example /v1). Breaking changes will have nowhere to go.")]


def check_errors(spec: dict[str, Any]) -> list[Finding]:
    out = []
    for path, method, op in _ops(spec):
        codes = {str(c) for c in op.get("responses", {})}
        if not any(c[:1] in ("4", "5") or c == "default" for c in codes):
            out.append(Finding(check="errors", severity="high", where=f"{method.upper()} {path}",
                               message="No error responses documented. Clients cannot know what failure looks like."))
    return out


def check_pagination(spec: dict[str, Any]) -> list[Finding]:
    out = []
    for path, method, op in _ops(spec):
        if method != "get" or path.rstrip("/").endswith("}"):
            continue
        response = resolve(spec, op.get("responses", {}).get("200", {}))
        schema = resolve(spec, response.get("content", {}).get("application/json", {}).get("schema", {}))
        names = {p.get("name") for p in _params(spec, path, op)}
        if schema.get("type") == "array" and not names & PAGE_PARAMS:
            out.append(Finding(check="pagination", severity="medium", where=f"GET {path}",
                               message="Returns a list with no limit or cursor. It will break when the data grows."))
    return out


def check_security(spec: dict[str, Any]) -> list[Finding]:
    if not spec.get("components", {}).get("securitySchemes"):
        return [Finding(check="security", severity="high", where="components",
                        message="No security scheme is defined.")]
    out = []
    for path, method, op in _ops(spec):
        effective = op["security"] if "security" in op else spec.get("security")
        if not effective:
            explicit = "security" in op
            out.append(Finding(
                check="security", severity="medium" if explicit else "high", where=f"{method.upper()} {path}",
                message="Operation is explicitly public. Confirm that is intended." if explicit
                else "Operation has no security requirement."))
    return out


def check_idempotency(spec: dict[str, Any]) -> list[Finding]:
    out = []
    for path, method, op in _ops(spec):
        names = {str(p.get("name", "")).lower() for p in _params(spec, path, op)}
        if method == "post" and "idempotency-key" not in names:
            out.append(Finding(check="idempotency", severity="low", where=f"POST {path}",
                               message="Accept an Idempotency-Key header so a retry cannot create a duplicate."))
    return out


def check_descriptions(spec: dict[str, Any]) -> list[Finding]:
    return [Finding(check="descriptions", severity="low", where=f"{m.upper()} {p}",
                    message="Add a summary so generated docs and SDKs are readable.")
            for p, m, op in _ops(spec) if not (op.get("summary") or op.get("description"))]


CHECKS: dict[str, Callable[[dict[str, Any]], list[Finding]]] = {
    "naming": check_naming, "versioning": check_versioning, "errors": check_errors,
    "pagination": check_pagination, "security": check_security, "idempotency": check_idempotency,
    "descriptions": check_descriptions,
}


class Summary(BaseModel):
    text: str


class State(TypedDict, total=False):
    spec: dict[str, Any]
    problem: str
    findings: Annotated[list[Finding], operator.add]  # parallel branches append here
    ordered: list[Finding]  # findings in a stable order (parallel branches finish in any order)
    score: int
    summary: str
    report: str


def validate(state: State) -> dict[str, Any]:
    spec = state["spec"]
    paths = spec.get("paths") if isinstance(spec, dict) else None
    if not isinstance(paths, dict) or not paths:
        return {"problem": "this does not look like an OpenAPI spec: there is no 'paths' section"}
    if len(paths) > MAX_PATHS:
        return {"problem": f"{len(paths)} paths is over the limit of {MAX_PATHS}"}
    return {"problem": ""}


def route(state: State) -> list[Send] | str:
    if state["problem"]:
        return "reject"
    return [Send("run_check", {"spec": state["spec"], "check": name}) for name in CHECKS]


def run_check(job: Any) -> dict[str, Any]:
    return {"findings": CHECKS[job["check"]](job["spec"])}


def score(state: State) -> dict[str, Any]:
    findings = sorted(state["findings"], key=lambda f: (-PENALTY[f.severity], f.check, f.where, f.message))
    return {"ordered": findings, "score": max(0, 100 - sum(PENALTY[f.severity] for f in findings))}


def summarise(state: State) -> dict[str, Any]:
    by_sev: dict[str, int] = {}
    for f in state["ordered"]:
        by_sev[f.severity] = by_sev.get(f.severity, 0) + 1
    fallback = Summary(text=(
        f"Score {state['score']}/100. "
        + (", ".join(f"{n} {s}" for s, n in sorted(by_sev.items(), key=lambda kv: -PENALTY[kv[0]])) + " findings."
           if by_sev else "No findings.")
    ))
    result = ask_json(
        "Summarise this API review in two plain sentences for a product owner. Use only the facts given. "
        'Return {"text": "..."}.',
        fallback.text + "\n" + "\n".join(f"{f.severity}: {f.where}: {f.message}" for f in state["ordered"]),
        Summary, fallback,
    )
    return {"summary": result.text}


def render(state: State) -> dict[str, Any]:
    lines = ["# API review", "", state["summary"], ""]
    for sev in ("high", "medium", "low"):
        group = [f for f in state["ordered"] if f.severity == sev]
        if group:
            lines += [f"## {sev.title()} priority", "", *(f"- `{f.where}` ({f.check}): {f.message}" for f in group), ""]
    return {"report": "\n".join(lines)}


def reject(state: State) -> dict[str, Any]:
    return {"ordered": [], "score": 0, "report": f"# API review not possible\n\n{state['problem']}"}


def build_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    g = StateGraph(State)
    g.add_node("validate", validate)
    g.add_node("run_check", cast("Any", run_check))  # receives a Send payload, not State
    g.add_node("score", score)
    g.add_node("summarise", summarise)
    g.add_node("render", render)
    g.add_node("reject", reject)
    g.add_edge(START, "validate")
    g.add_conditional_edges("validate", route, ["run_check", "reject"])
    g.add_edge("run_check", "score")
    g.add_edge("score", "summarise")
    g.add_edge("summarise", "render")
    g.add_edge("render", END)
    g.add_edge("reject", END)
    return g.compile()
