import json
from pathlib import Path

import pytest
import yaml

from api_reviewer.graph import (
    CHECKS,
    MAX_PATHS,
    build_graph,
    check_naming,
    check_pagination,
    check_security,
    resolve,
)

DATA = Path(__file__).parents[1] / "data"


def load(name):
    text = (DATA / name).read_text(encoding="utf-8")
    return yaml.safe_load(text) if name.endswith(".yaml") else json.loads(text)


def review(spec):
    return build_graph().invoke({"spec": spec})


def test_all_checks_ran_in_parallel_and_merged():
    out = review(load("orders-api.json"))
    assert {f.check for f in out["ordered"]} == set(CHECKS)
    assert len(out["findings"]) == len(out["ordered"])  # nothing lost, nothing doubled


def test_flawed_spec_gets_specific_findings():
    got = {(f.check, f.where) for f in review(load("orders-api.json"))["ordered"]}
    assert ("naming", "/getOrder/{id}") in got
    assert ("pagination", "GET /orders") in got
    assert ("versioning", "servers/paths") in got
    assert ("security", "components") in got
    assert ("errors", "POST /orders") in got
    assert ("descriptions", "GET /orders") in got
    assert ("pagination", "GET /customers") not in got  # has a limit parameter


def test_good_spec_scores_100():
    out = review(load("good-api.json"))
    assert out["score"] == 100
    assert out["ordered"] == []


def test_flawed_spec_scores_lower_and_report_orders_by_priority():
    out = review(load("orders-api.json"))
    assert out["score"] < 50
    assert out["report"].index("## High") < out["report"].index("## Medium")


def test_same_spec_gives_identical_report_every_time():
    spec = load("orders-api.json")
    assert review(spec)["report"] == review(spec)["report"]


def test_refs_are_followed_so_good_specs_are_not_blamed():
    got = {(f.check, f.where) for f in review(load("refs-api.yaml"))["ordered"]}
    assert ("pagination", "GET /shipments") not in got  # limit comes from a path-level $ref
    assert ("pagination", "GET /unpaged") in got  # array found through two levels of $ref
    assert not any(c == "security" for c, _ in got)


def test_explicitly_public_operation_is_flagged_for_confirmation():
    spec = load("good-api.json")
    spec["paths"]["/parcels"]["get"]["security"] = []
    found = check_security(spec)
    assert [f.severity for f in found] == ["medium"]
    assert "explicitly public" in found[0].message


@pytest.mark.parametrize("bad", [{}, {"paths": {}}, {"paths": []}, "not a spec", None])
def test_things_that_are_not_specs_are_rejected_clearly(bad):
    out = review(bad)
    assert out["score"] == 0
    assert "OpenAPI" in out["report"]


def test_oversized_spec_is_rejected():
    spec = {"paths": {f"/p{i}": {} for i in range(MAX_PATHS + 1)}}
    assert "over the limit" in review(spec)["report"]


def test_reference_loops_and_external_refs_do_not_hang_or_crash():
    spec = {"a": {"$ref": "#/b"}, "b": {"$ref": "#/a"}}
    assert resolve(spec, {"$ref": "#/a"}) == {}
    assert resolve(spec, {"$ref": "https://example.com/x.json"}) == {}
    assert resolve(spec, {"$ref": "#/missing/deep"}) == {}


def test_single_checks_are_plain_functions():
    assert check_naming({"paths": {"/create_user": {}}})[0].severity == "medium"
    assert check_pagination({"paths": {}}) == []
