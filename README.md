# API design reviewer

[![ci](https://github.com/NDapsIQ-Systems/api-design-reviewer/actions/workflows/ci.yml/badge.svg)](https://github.com/NDapsIQ-Systems/api-design-reviewer/actions/workflows/ci.yml) [![licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

> An API mistake costs a minute to fix on paper and a quarter to fix once clients depend on it.

## The scenario
A team opens a pull request with a new API spec. Before anyone writes code, the reviewer scores the design and lists fixes by priority, and it can **fail the build** if the score is below your bar. It reads OpenAPI in JSON or YAML, and follows `$ref` links the way real specs use them.

Seven checks run **in parallel**: naming, versioning, error responses, pagination, security, idempotency, and descriptions.

```
$ api-reviewer data/orders-api.json
Score 16/100. 4 high, 2 medium, 5 low findings.
## High priority
- `POST /orders` (errors): No error responses documented. ...
- `servers/paths` (versioning): No version in the URL (for example /v1). ...
```

```mermaid
flowchart LR
  S((spec)) --> V{valid spec?}
  V -- no --> X[clear error]
  V -- yes --> N[naming] & VE[versioning] & E[errors] & P[pagination] & C[security] & I[idempotency] & D[descriptions]
  N & VE & E & P & C & I & D --> M[merge, sort, score] --> R[report]
```

## Use it as a pull-request gate
```
api-reviewer openapi.yaml --fail-under 80                 # exit 1 when the score is under 80
api-reviewer openapi.yaml --format github --fail-under 80 # inline annotations on the pull request
```
Example workflow step:
```yaml
- run: pip install "git+https://github.com/NDapsIQ-Systems/api-design-reviewer"
- run: api-reviewer openapi.yaml --format github --fail-under 80
```
(Works once the repository is public. This repo's own CI runs the same gate on its good sample.)

## Run it here
```
pip install -e ".[dev]"
api-reviewer data/orders-api.json     # flawed sample
api-reviewer data/good-api.json       # clean sample, 100
api-reviewer data/refs-api.yaml       # YAML with $ref
pytest
```

## Engineering notes
- **Fan-out with `Send`, merged by a reducer,** then sorted, so output is identical every run even though branches finish in any order.
- **`$ref` aware, loop safe.** References are followed (path-level parameters, shared responses, schemas); a reference loop or external link is ignored, not followed. A test found and fixed a real bug here.
- **Public endpoints are noticed.** An operation with `security: []` is flagged "confirm this is intended", not silently passed.
- **Each check is a plain function** you can test and extend in a few lines.

## Limits
A rules-of-thumb reviewer, not a full OpenAPI linter. Only local `$ref`s are followed.

## Stands alone, part of a set
This repository is complete on its own: its own tests, container, CI and licence. It is one of five NDapsIQ AI examples, all built on the same principle: *certainty where it counts, AI where it helps*.

- [Requirements review](https://github.com/NDapsIQ-Systems/requirements-review)
- [Guarded actions](https://github.com/NDapsIQ-Systems/guarded-actions)
- [Legacy modernization planner](https://github.com/NDapsIQ-Systems/legacy-modernization-planner)
- [Fault triage](https://github.com/NDapsIQ-Systems/fault-triage)

Services and contact: [ndapsiq.com](https://www.ndapsiq.com)
