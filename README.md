# LLM Observatory

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![CI](https://github.com/Magic-Lab-Studio/observer/actions/workflows/ci.yml/badge.svg)](https://github.com/Magic-Lab-Studio/observer/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/magic-lab-observer.svg)](https://pypi.org/project/magic-lab-observer/)

Observer is a local-first, self-hosted observability and evaluation platform for
LLM and agentic systems. It stores traces in SQLite or PostgreSQL that you
control, works with local or hosted models, and requires no Observer cloud
account.

![Observer dashboard overview: KPIs with sparklines, activity and p95 latency, latency distribution, time per stage, models, alert banner](docs/assets/ui-overview.png)

_The dashboard above was rendered from synthetic telemetry. The clean-runner
[quickstart smoke test](.github/workflows/quickstart-smoke.yml) still captures its own screenshot
as a CI artifact._

## What's new: a redesigned dashboard

The dashboard was rebuilt as a dense, dark console: sidebar navigation, a global time range and
environment filter, live updates, and charts that use the whole screen. The interface is available in
English and Spanish: pick the language with the ES/EN switch in the header (the choice is remembered;
the default follows the browser language).

- **Overview** — traces, trace and span error rates, p50/p95 trace duration, LLM and tool span counts
  and cost ("–" when no span reported one) for any instrumented application, an activity/latency
  chart, latency histogram and model share. Agent-runtime views (turns, time to first token, fallback
  rate, per-stage time) appear only when that telemetry exists. The KPIs come from server aggregates;
  the histogram and the recent/slowest lists still use a sample of the latest 1,000 traces.
- **Providers** — a per-model table (calls, errors, latency, tokens, cost) for any instrumented
  application. With fallback-chain telemetry (`llm.chain`) it also shows the chain in the order it is
  tried, per-provider success rate, 429/timeout/error counts, how often each one answered, fallback
  depth, common routes and the average turn score, and flags providers that are configured but never
  reached.

![Providers: fallback chain, per-provider table, fallback depth, latency and routes](docs/assets/ui-providers.png)

- **Alerts** — threshold rules over a sliding window (error rate, p95 latency, fallback rate, provider
  failures, providers out of quota, ...), a global banner and optional desktop notifications.

![Alerts: open alerts, rules and history](docs/assets/ui-alerts.png)

- **Evaluations** — every turn gets an operational-health score without a model (reliability,
  completeness, degradation, fallback, latency, time to first token); answer correctness is shown as
  unknown until measured. Health by model and a per-criterion breakdown of each turn.

![Evaluations: quality by model, score distribution and the breakdown of one turn](docs/assets/ui-evaluations.png)

- **Explore** — a query builder over turns, provider attempts and evaluations (measure, aggregation,
  group by, granularity). The query lives in the URL so it can be shared, and views can be saved.

![Explore: p95 turn duration by provider over time](docs/assets/ui-explore.png)

Explore, Alerts and Evaluations work for any project, not only Manitos: the **Project** selector in
the header (next to the environment and time range) picks it. It defaults to the project with the most
recent trace and remembers the choice (`?project=` in the URL and the browser's storage).

- **Trace detail** — a hierarchical waterfall, a per-stage time bar, a warning when the same tool call
  repeats (possible loop; the alert metric `loop_rate` counts the traces with one) and, for `llm.chain`
  spans, the provider-by-provider attempts of that turn.

![Trace detail with the llm.chain attempts of one turn](docs/assets/ui-trace-detail.png)

The Providers chain views read `llm.chain` spans and an optional metadata-only provider snapshot
(`POST /v1/providers/snapshot`, never keys); see
[docs/manitos-integration.md](docs/manitos-integration.md#llm-provider-chain-proveedores-page).
_These screenshots were rendered from synthetic telemetry._

## Features

- **Multi-framework tracing** — Auto-instrument OpenAI, Anthropic, LangChain
- **Agent runtime integration** — Versioned adapters for metadata-only telemetry
- **Cost tracking** — One price table shared by the SDK and the backend (`sdk/python/src/llm_observatory/pricing.json`, each price with its source and check date); the backend completes a span's missing cost and reports the paid-price equivalent of free tiers (see [Cost](#cost))
- **Evaluation engine** — LLM-as-Judge with YAML rubric, rule-based metrics, human feedback
- **Real-time dashboard** — Live trace streaming via WebSocket, time-range filtering
- **CLI tools** — Query, export, import, and evaluate traces from the terminal
- **SQLite & PostgreSQL** — Local dev with SQLite, production with PostgreSQL

## Privacy and data collection

Observer has no built-in product analytics or managed telemetry service. Your
Observer data plane runs on infrastructure you control. What enters that data
plane depends on how you instrument the application:

- Generic Python and TypeScript auto-instrumentation captures model inputs and
  outputs, token usage, timing, cost, status, model/provider identifiers, and
  user-supplied span attributes by default. Inputs and outputs can contain raw
  prompts or model responses.
- Direct HTTP instrumentation can be metadata-only: omit `input` and `output`
  and send only the operational fields your retention policy permits.
- The reference runtime integration is documented for metadata-only telemetry.
  Its compatibility schema still accepts generic `input` and `output` fields,
  so exporters must omit content and deployments should verify stored data.
- Observer does not require actor identity, provider credentials, or secrets in
  trace payloads. Do not place API keys, personal data, or secret-bearing URLs
  in spans or attributes.
- Rule-based evaluation stays local. Enabling LLM-as-Judge with
  `OPENAI_API_KEY` sends the selected evaluation context to the configured model
  provider under that provider's data policy.

Treat the database as sensitive whenever content capture is enabled. Configure
authentication, TLS, access control, backups, retention, and deletion before a
shared deployment. See [First-time setup](docs/first-time-setup.md#4-choose-a-privacy-mode).

## How Observer compares

Observer deliberately favors a small, inspectable self-hosted deployment over
the broadest integration catalog. This table is a starting point, not a claim
that one tool fits every team.

| Project | Strongest fit | Where it is stronger than Observer | Where Observer is simpler |
| --- | --- | --- | --- |
| **Observer** | A compact local data plane with traces, evaluations, cost/latency analytics, CLI, and dashboard | — | SQLite for a single-node start; API, dashboard, and database are the complete core stack |
| [Langfuse](https://langfuse.com/docs/observability/overview) | Mature end-to-end LLM engineering workflows | Prompt management, datasets, experiments, custom dashboards, and production-scale ingestion | Observer avoids the ClickHouse, Redis/Valkey, and object-storage services used by production Langfuse self-hosting |
| [Arize Phoenix](https://arize.com/docs/phoenix/) | OpenTelemetry/OpenInference tracing and systematic experimentation | Broader instrumentation, datasets, experiments, prompt playground, and a larger ecosystem | Observer offers a narrower API and SQLite path when those workflows are unnecessary |
| [Helicone](https://docs.helicone.ai/getting-started/platform-overview) | Gateway-first routing and observability | Provider gateway, routing, and proxy-based onboarding | Observer is not in the model request path and can ingest traces directly |
| [OpenLLMetry](https://github.com/traceloop/openllmetry) | OpenTelemetry instrumentation for an existing observability stack | Much broader provider, framework, vector database, and OTLP backend coverage | Observer includes its own storage, analytics API, evaluation engine, CLI, and dashboard |

Comparison checked against the linked project documentation on 2026-08-07.

## Quick Start

For a guided installation, first trace, application integration, privacy choices,
and production checklist, see [First-time setup](docs/first-time-setup.md).

Copy [`.env.example`](.env.example) when you need to customize the backend. The
checked-in values are development examples, not production credentials.

### Prerequisites

| Component | Requirement |
|---|---|
| Containers (recommended path) | Docker with Compose v2, or Podman with `podman-compose` |
| Backend, Python SDK, CLI | Python 3.10 or newer (CI runs 3.13; the pinned local profile uses 3.12) |
| Dashboard, TypeScript SDK | Node.js 22.12 or newer (`engines` in `package.json`; Node 20 is not supported) |
| Database | SQLite (bundled, single node) or PostgreSQL 16 |

### Docker Compose (recommended)

Compose has no default database password and refuses to start without one. Set it first (keep
it in a `.env` file next to `compose.yaml` so restarts reuse it and the data stays
readable):

```bash
git clone https://github.com/Magic-Lab-Studio/observer.git
cd observer
echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)" >> .env
docker compose up -d
```

| Service    | Address                   |
|------------|---------------------------|
| Backend    | http://127.0.0.1:8000     |
| Dashboard  | http://127.0.0.1:5173     |
| PostgreSQL | not published: only the backend reaches it on the compose network (see the comment in `compose.yaml` to publish it on loopback) |

If 8000 or 5173 is already taken, pick other host ports in the same `.env`
(`OBSERVER_API_PORT=18000`, `OBSERVER_DASHBOARD_PORT=15173`); the containers keep listening on
8000 and 5173 inside the compose network. Both published ports bind to loopback. `docker compose down` keeps the data (the
`postgres_data` volume); `docker compose down -v` deletes it.

To check an installation end to end, run the six agent scenarios against it (Python SDK and
`anthropic` installed; no API key and no network, the model calls are mocked):

```bash
python scripts/agent_scenarios.py --endpoint http://127.0.0.1:8000 --slow-seconds 2
```

### Podman Compose

The same `compose.yaml` works with `podman-compose`, which reads it by default:

```bash
echo "POSTGRES_PASSWORD=$(openssl rand -hex 16)" >> .env
podman-compose up -d
```

`compose.yaml` names its containers (`llm-observatory-postgres`, `-backend`, `-dashboard`), with
Docker or Podman, so one stack runs per machine: stop the first before starting another copy.

### Manual Setup

**1. Start PostgreSQL:**

```bash
podman run -d --name postgres -p 5432:5432 \
  -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=observatory \
  postgres:16-alpine
```

**2. Backend:**

```bash
cd backend
pip install -e ".[dev,sqlite]"
alembic upgrade head
uvicorn app.main:app --reload
```

**3. Dashboard:**

```bash
cd dashboard
npm install
npm run dev
```

## Project Structure

```
observer/
├── backend/                  # FastAPI backend + evaluation engine
│   ├── app/
│   │   ├── api/              # Route handlers (traces, evaluations, analytics)
│   │   ├── evaluators/       # LLM-as-Judge, rubric engine (YAML/JSON)
│   │   ├── models/           # SQLAlchemy models
│   │   └── main.py           # App entrypoint, health check
│   └── alembic/              # Database migrations
├── dashboard/                # React + Vite + Tailwind
│   └── src/
│       ├── pages/            # Overview, Traces, TraceDetail, Evaluations
│       ├── components/       # TraceWaterfall, ErrorBoundary, shared
│       ├── api.ts            # Centralized API client
│       └── types.ts          # Shared TypeScript interfaces
├── sdk/
│   ├── python/               # magic-lab-observer PyPI package
│   └── typescript/           # @magic-lab-studio/observer (built from source; not on npm for now)
├── cli/                      # llm-observatory CLI
├── compose.yaml
└── .github/workflows/ci.yml
```

## Backend API

Base URL: `http://localhost:8000`

| Method   | Endpoint                          | Description                      |
|----------|-----------------------------------|----------------------------------|
| `GET`    | `/`                               | Service name and version         |
| `GET`    | `/health`                         | Health check (db status, version; 503 when degraded) |
| `POST`   | `/v1/traces/batch`                | Ingest traces                    |
| `POST`   | `/v1/traces`                      | Create one trace                 |
| `POST`   | `/v1/traces/import`               | Import traces exported as JSON   |
| `POST`   | `/v1/ingest/manitos/traces`       | Versioned integration ingestion   |
| `GET`    | `/v1/traces`                      | List traces (paginated)          |
| `GET`    | `/v1/traces/{id}`                 | Get trace detail                 |
| `GET`    | `/v1/traces/{id}/spans`           | Spans of a trace                 |
| `GET`    | `/v1/traces/{id}/diagnostics`     | Repeated-tool-call (loop) warnings and the turn's outcome |
| `GET`    | `/v1/agent/turns`                 | Outcome and reason of each turn of a project |
| `GET`    | `/v1/agent/contract`              | The agent span contract (`observer.agent.v1`) |
| `DELETE` | `/v1/traces/{id}`                 | Delete trace                     |
| `POST`   | `/v1/traces/batch-delete`         | Bulk delete traces               |
| `GET`    | `/v1/traces/{id}/evaluations`     | Evaluations for a trace          |
| `GET`    | `/v1/traces/export`               | Export traces as JSON            |
| `GET`    | `/v1/evaluations`                 | List evaluations                 |
| `POST`   | `/v1/evaluations`                 | Create evaluation                |
| `GET`    | `/v1/evaluations/{id}`            | Get an evaluation                |
| `DELETE` | `/v1/evaluations/{id}`            | Delete an evaluation             |
| `POST`   | `/v1/evaluations/run`             | Run evaluator on a trace         |
| `GET`    | `/v1/evaluations/summary`         | Aggregated eval stats            |
| `GET`    | `/v1/analytics/summary`           | Trace analytics                  |
| `GET`    | `/v1/analytics/timeline`          | Trace counts over time           |
| `GET`    | `/v1/analytics/cost-by-model`     | Cost by model: paid, paid-price equivalent, tokens, price status |
| `GET`    | `/v1/costs/summary`               | Cost per outcome: spend by bucket (useful, failed, error, repeated, unknown), per answered turn, top-5% users, per model |
| `GET`    | `/v1/costs/changes`               | Cost per merged change: spend on merged and abandoned changes over the merged count; open and unattributed spend apart (traces carry `vcs.change` or `vcs.commit`) |
| `POST`   | `/v1/vcs/events`                  | CI hook: a change (pull request) `merged` or `closed` unmerged, with its commit; reporting twice records once |
| `GET`    | `/v1/agent/funnel`                | Gate funnel: per gate, turns seen, passed and stopped, stop reason codes |
| `GET`    | `/v1/agent/budgets`               | Time budget per stage (project section `budgets`): turns over budget, p50/p95 |
| `GET`    | `/v1/governance/{decisions,denials,approvals,skills}` | Governance spans of an agent (contract attributes only) |
| `GET`    | `/v1/governance/summary`          | Governance span counts by outcome |
| `GET`    | `/v1/governance/turns/{trace_id}` | One turn's path: decision, permission, answer, tool, skill |
| `GET`    | `/v1/analytics/sessions`          | Unique sessions with stats       |
| `GET`    | `/v1/analytics/manitos-quality`   | Integration quality and latency   |
| `GET`    | `/v1/analytics/projects`          | Projects with traces, newest first |
| `GET`    | `/v1/analytics/overview`          | Overview buckets, latency histogram, slowest traces and stage timings over every trace in range |
| `GET`    | `/v1/analytics/environments`      | Environments that have traces |
| `GET`    | `/v1/providers/`                  | LLM provider chain statistics     |
| `GET`    | `/v1/providers/models`            | Per-model calls, errors, latency, tokens, cost |
| `POST`   | `/v1/providers/snapshot`          | Provider configuration snapshot   |
| `GET`    | `/v1/alerts/metrics`              | Metrics an alert rule can watch   |
| `GET`    | `/v1/alerts/rules`                | List alert rules                  |
| `POST`   | `/v1/alerts/rules`                | Create an alert rule              |
| `PATCH`  | `/v1/alerts/rules/{id}`           | Edit or enable/disable a rule     |
| `DELETE` | `/v1/alerts/rules/{id}`           | Delete a rule and its events      |
| `GET`    | `/v1/alerts/events`               | Alert events (`?state=open`)      |
| `POST`   | `/v1/alerts/events/{id}/ack`      | Mark an alert as seen             |
| `POST`   | `/v1/alerts/evaluate`             | Evaluate all rules now            |
| `POST`   | `/v1/otlp/v1/traces`              | Standard OTLP/HTTP trace receiver |
| `GET`    | `/v1/privacy/projects`            | Capture mode per project + what is stored |
| `PUT`    | `/v1/privacy/projects/{id}`       | Set a project's capture mode      |
| `DELETE` | `/v1/privacy/projects/{id}`       | Back to the path defaults         |
| `POST`   | `/v1/privacy/projects/{id}/enforce` | Rewrite stored data to the mode (`confirm`) |
| `GET`    | `/v1/datasets`                    | List test-case datasets           |
| `POST`   | `/v1/datasets`                    | Create a dataset                  |
| `GET`    | `/v1/datasets/{id}`               | A dataset with its cases          |
| `GET`    | `/v1/datasets/{id}/export`        | Portable `observer.dataset.v1`    |
| `POST`   | `/v1/datasets/{id}/items`         | Save a case (optionally from a trace) |
| `PATCH`  | `/v1/datasets/items/{id}`         | Edit a case                       |
| `DELETE` | `/v1/datasets/items/{id}`         | Delete a case                     |
| `DELETE` | `/v1/datasets/{id}`               | Delete a dataset and its cases    |
| `POST`   | `/v1/datasets/{id}/runs`          | Record a run: version + a trace per case |
| `GET`    | `/v1/datasets/{id}/runs`          | Runs of a dataset with summaries  |
| `GET`    | `/v1/datasets/{id}/compare`       | Case-by-case diff (`?base=&candidate=`) |
| `GET`    | `/v1/datasets/runs/{id}`          | One run with every case result    |
| `DELETE` | `/v1/datasets/runs/{id}`          | Delete a run                      |
| `GET`    | `/v1/ingest/health`               | Last trace and counts per project |
| `GET`    | `/v1/evaluations/by-model`        | Turn health by model and provider |
| `POST`   | `/v1/analytics/query`             | Flexible metrics query            |
| `GET`    | `/v1/analytics/query/schema`      | Views, measures and dimensions    |
| `WS`     | `/ws/live`                        | Live updates for the dashboard    |

When `OBSERVATORY_API_KEY` is set, `/docs`, `/redoc` and `/openapi.json` are disabled.

The integration endpoint uses the versioned `manitos.telemetry.v1` envelope, accepts
opaque session identifiers, and safely deduplicates exporter retries. See
[docs/manitos-integration.md](docs/manitos-integration.md) for the published contract.

### Metrics explorer

`POST /v1/analytics/query` aggregates stored telemetry by dimension and time, in the spirit of
Langfuse's metrics API. A request names a **view** (`turns`, `provider_attempts` or `evaluations`),
**metrics** (a measure plus `count`, `sum`, `avg`, `min`, `max`, `p50`, `p95` or `p99`; `avg` of a
0/1 field is a rate), up to two **dimensions** to group by (environment, model, provider, language,
intent, status, ...), **filters** (`=`, `!=`, `in`), a range (`hours` or `from_time`/`to_time`), an
optional **granularity** (`minute`, `hour`, `day` or `auto`) and a `row_limit` (at most 1000).
Every field is checked against a fixed list per view (`GET /v1/analytics/query/schema`), so nothing
in the request becomes a column or an expression; session and turn ids can filter but never group.

```json
{"view": "turns", "hours": 168, "granularity": "day",
 "metrics": [{"measure": "duration_ms", "aggregation": "p95"}],
 "dimensions": ["provider"],
 "filters": [{"field": "environment", "op": "=", "value": "prod"}]}
```

The dashboard's **Explore** page builds these queries from selectors, keeps the query in the URL so
it can be shared, and saves named views in the browser. The Overview reads its series and latency
KPIs from the same endpoint, so 7 d and 30 d ranges use every turn.

### Automatic turn evaluations

Every Manitos turn is scored without a model by a deterministic rubric (`manitos_turn@3`) of
**operational health**: reliability (error / tool error), completeness (truncated), degradation,
fallback, latency and time to first token, with fixed weights; a turn passes at 0.6 unless it failed
outright. These signals say how the turn ran, not whether the answer was right, so **correctness is
reported as unknown** and the overall score is capped at 0.89 (grade B) until a real signal exists.
Scores of the previous rubric are replaced when the turn is re-scored. A background sweep
(`OBSERVATORY_AUTO_EVAL_INTERVAL_SEC`, default 60; `OBSERVATORY_AUTO_EVAL=0` turns it off;
`OBSERVATORY_AUTO_EVAL_DAYS`, default 7) scores recent turns that have no evaluation yet and also
backfills history. Evaluations are idempotent (the id derives from the trace and the rubric). The
Evaluations page shows health by model, both axes, the grade and the per-criterion breakdown.

Traces of any other project (Python SDK, OTLP) are scored by `generic_turn@1` from what every trace
has: reliability (trace error; a failed span in a trace that recovered scores half), completeness (an
LLM finish reason `length` or `max_tokens`) and latency, with the same steps, cap and pass rule. A
trace is scored 30 s after it ends, so spans exported later are in. Their model comes from the LLM
spans' `gen_ai.response.model` (or `gen_ai.request.model`), so Explore can group them by model.

### Capture privacy per project

Each project has a capture mode, set on the **Privacy** page or with `PUT /v1/privacy/projects/{id}`:
`metadata` (no inputs/outputs; content-like attributes dropped), `redacted` (everything kept, but
emails, phone numbers, card and ID numbers, tokens and keys are masked) or `full`. It applies on
every ingestion path (SDK, Manitos, OTLP). Without a project mode each path keeps its default (SDK
and Manitos store what they send, OTLP stores metadata only); `OBSERVATORY_CAPTURE_DEFAULT`
overrides those defaults. The page also reports, from the latest spans, how many hold an input, an
output or sensitive patterns, so a mode can be checked instead of trusted, and **Apply to stored
data** rewrites what is already stored (irreversible, asks for confirmation). Redaction is
pattern-based: it does not detect names or addresses. Details: [docs/privacy.md](docs/privacy.md).

### Standard OpenTelemetry (OTLP) ingestion

Point any stock OpenTelemetry exporter at `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:8000/v1/otlp`
(protobuf or JSON, optionally gzipped) and its traces appear without the Observer SDK. GenAI
conventions map to Observer span types, tokens and tools. Content-like attributes are dropped by
default (`OBSERVATORY_OTLP_CAPTURE=metadata`). Mapping, privacy and limits: [docs/otlp.md](docs/otlp.md).

### Security

Compose binds to loopback, does not publish PostgreSQL and requires `POSTGRES_PASSWORD`; the API is open
unless `OBSERVATORY_API_KEY` is set. Untrusted input has size limits and the rate limiter ignores
unvalidated tokens. Read [docs/security.md](docs/security.md) before exposing Observer on a network.

### Read-only MCP server

`observer-mcp` lets Claude Code, Codex or any MCP client investigate Observer without screenshots:
failed traces with reasons, one trace's spans, tools and provider chain, alerts, datasets, version
comparisons and metric queries. Read-only; trace input/output and any attribute outside an
allow-list are never returned unless `OBSERVER_MCP_CONTENT=1`. Setup and tools: [docs/mcp.md](docs/mcp.md).

### Cost

A span sent with a model (`model`, `gen_ai.response.model` or `gen_ai.request.model`) and token
counts but no `cost_usd` is priced from `backend/app/pricing.json`, a copy of the SDK's table
(`backend/tests/test_cost.py` fails when they differ). A model the table does not know keeps an
empty cost: unknown is never reported as free. Providers used on their free tier go in
`OBSERVATORY_FREE_TIER_PROVIDERS` (for example `groq,google,cloudflare`): their spans cost 0 and
carry the paid list price as `cost.equivalent_usd`, which `/v1/analytics/cost-by-model` sums as
`equivalent_cost_usd`. Local models (`ollama`, `llamacpp`, `.gguf`) cost 0.

### Governance

`/v1/governance` lists the `decision`, `security`, `approval` and `skill` spans an agent sends
(ManitOS contract `manitos.telemetry.v1`), keeping only the contract's attribute keys and never
input or output, and rebuilds one turn's path. The dashboard's **Gobernanza** page and the MCP
tools `list_denials` and `list_decisions` read it.

### Agent outcomes

Any agent can say how a turn ended and why with the agent span contract `observer.agent.v1`
([docs/agent-spans.md](docs/agent-spans.md)): an outcome (`answered`, `degraded`, `abstained`,
`clarification`, `refused`, `failed`, `cancelled`) and typed spans (`decision`, `tool`, `retrieval`, `gate`,
`verification`, `replan`, `close`). Turns that declare nothing get an outcome derived on read, and
`unknown` when there is no evidence. `/v1/agent/turns` lists outcomes and reasons, Explore groups
by outcome, and the alert metrics `outcome_<outcome>_rate` and `abstained_with_evidence_rate`
(an abstention whose retrieval did find passages) watch them. Keys are metadata only, so they
survive the `metadata` capture mode. A reply that only says "I could not find it" counts as `answered` unless the agent
declares the abstention ([how](docs/agent-spans.md#declaring-an-abstention)).

### Events a system already emits

A system that already logs JSON events (a job id, an event name, started/completed pairs) can be
observed without new instrumentation. A YAML mapping says how events become traces, and
`observer-ingest --mapping map.yaml --from events.jsonl --project my-agent [--dry-run]` sends them
to `POST /v1/ingest/events`. Ingestion is idempotent, and fields the mapping does not name are
never stored. See [docs/event-ingest.md](docs/event-ingest.md).

### Groundedness

Does a reply stand on what its trace actually read? Per project, off by default. The `rules` mode
calls no model:
- a reply that cites a source the trace never fetched is unsupported;
- so is one that states a number its tool outputs do not contain;
- the share of supported claims is the score.

Results appear per model on Evaluations and in an Explore view. The alert metric is
`ungrounded_rate`, and a test case can expect `groundedness >= level`. Configure it on the Privacy
page or with `PUT /v1/projects/{id}/config/groundedness`. Without stored content the result is
`unknown`, never a pass. The model-judge mode is not built yet. See
[docs/groundedness.md](docs/groundedness.md).

### Ingestion reliability

The Python SDK exporter retries only what can succeed later (network errors, 408/425/429/5xx) with
exponential backoff and jitter, honours `Retry-After`, and counts permanent 4xx answers as
rejected instead of retrying them. Pass `spool_dir` to keep batches that still fail on disk (mode
0600, unencrypted, bounded by `spool_max_bytes`) and resend them oldest first after the backend
returns or the process restarts. `spool_max_age_seconds` (off by default) deletes a batch older
than that without sending it, for data that must not linger on disk or that is useless once stale.
`exporter.stats()` reports `exported, retried, rejected, dropped, spooled, recovered, spool_evicted,
spool_expired, pending`; `exporter.send_report("my-project")` sends them to
`POST /v1/ingest/sender-report`, so the Observer can show what never reached it (spans dropped,
evicted, expired or rejected, and those still waiting) next to each project's intake. `/v1/traces/batch` is idempotent (a retried batch does
not fail on spans already stored) and rate-limited by `RATE_LIMIT_BATCH` (default `120/minute`).
`GET /v1/ingest/health` and the Overview card show when each project last sent a trace; the alert
metric **Minutes without traces** (`ingest_silence_minutes`) notifies when one goes quiet.

### Test cases (datasets)

On a trace page, **Save as case** stores a failure as a reusable test case in a dataset. A case is
**metadata only**: nothing from the trace's input or output is copied. It records what was observed
(intent, tool names, model, health signals) and what a person expects of the next run: tools that
must or must not be used, health conditions (no error, no truncation, no degradation, no fallback,
maximum duration), phrases the reply must or must not contain (typed by the person), and an
optional human verdict (correct / incorrect). Cases keep their source trace id but outlive it when
retention purges the trace. `GET /v1/datasets/{id}/export` returns the `observer.dataset.v1` JSON
that later steps (run comparison, a CI regression command) read. Note: Manitos exports one metadata-only
tool span per executed call (name, outcome, duration; never arguments or results) since its PR #36,
so `observed.tools` is filled for turns recorded after that version; earlier traces have none.

### Runs and version comparison

Observer does not execute the agent. Whoever ran the cases (a developer, CI) reports a **run**:
`POST /v1/datasets/{id}/runs` with the version (`commit`, `model`, a small `config` map; the rubric
version is added by Observer) and the trace each case produced. Observer checks every case against
its trace: health conditions are verified; tool expectations are verified only when the trace has
tool spans, and text phrases only when the trace stored its reply (the root span's output; it is
read for the check and not copied). Anything it cannot decide is
**unknown**, never a silent pass, and a run's pass rate counts decided cases only. The Cases page
lists the runs of a dataset and compares two of them case by case (regressed, improved, same,
unstable, no data, missing), with the difference in health score, duration and configuration.

A run may repeat a case: give each result a `repetition` (0, 1, 2, …). A case whose repetitions
both passed and failed is **unstable** (the same input, different outcomes): the run reports it with
its distribution (`{"pass": 3, "fail": 2, "unknown": 0}`) and an entropy (0 when the repetitions
agree, 1 at an even split; 3 of 5 is 0.971), counts it apart from passes and failures, and a
comparison marks it `unstable`, not regressed. A run without repetitions reads as before.

### Regression gate for CI

`observer-regression` decides from stored runs whether a version may ship. After the pipeline has
run the dataset's cases, point it at the traces they produced:

```bash
observer-regression --dataset regresiones \
  --results results.json --name "$GITHUB_SHA" --commit "$GITHUB_SHA" --model gemma3-4b \
  --baseline previous --max-regressions 0 --report regression.json
```

`results.json` is a list of `{"case_trace": "<trace the case was saved from>", "trace_id":
"<trace this run produced>"}` (or `item_id` instead of `case_trace`; add `"repetition": n` when a
case ran more than once). Without `--results` it gates
an already recorded run (`--candidate latest` by default). Exit codes: `0` passes, `1` regression or
threshold failure (reasons on stderr, JSON on stdout, optional `observer.regression.v1` report),
`2` it could not decide (Observer unreachable, unknown dataset or run, bad arguments).

`observer-replay` runs the cases for you, N times each, against your agent's HTTP endpoint, so a
case that passes only sometimes shows as `unstable` instead of pass or fail. Observer keeps no case
inputs, so export the dataset and add an `input` to each item locally first:

```bash
curl -s "$OBSERVER_URL/v1/datasets/$DATASET/export" > cases.json   # then add "input" to each item
observer-replay --cases cases.json --endpoint http://127.0.0.1:9000/turn --repeat 5 \
  --trace-field meta.trace_id --out results.json --record --name nightly --pause 2
observer-regression --dataset "$DATASET" --candidate latest --max-unstable 0
```

To replay real conversations instead, pass their logs: `observer-replay --session chat.jsonl
--endpoint ... --repeat 3`. Each user turn (`{"role": "user", "content": ...}` or `{"input": ...}`)
is sent in order, with `conversation` and `turn` added to the body so the agent keeps the context;
each repetition is its own conversation. `--record` needs every turn to name the trace it produced
(`--session-trace-field`, default `trace_id`).

Each call is a POST of `{"input": ..., "case": ..., "repetition": n}`; the agent exports its trace
as usual and answers with its id (a JSON field, or the `X-Observer-Trace-Id` header). Exit codes:
`0` every call was traced, `1` some calls failed (the rest are written and recorded), `2` nothing
could be run.

Rules: with a baseline, more than `--max-regressions` cases going pass → fail blocks (default 0);
without one, any failed case blocks (`--max-failures` changes it). `--min-pass-rate` and
`--max-health-drop` add thresholds. Cases it cannot verify are **unknown** and reported apart;
`--fail-on-unknown` blocks on them, and a run where nothing could be verified **fails** unless
`--allow-unverified` is given, so the gate never goes green on no evidence. Unstable cases are
reported apart too and do not block by default; `--fail-on-unstable` blocks on any, and
`--max-unstable N` on more than N. `OBSERVER_URL` and
`OBSERVATORY_API_KEY` supply the address and key.

### Alerts

Rules watch a metric over a sliding window (error rate, p50/p95 latency, share of turns on the
fallback path, degraded/truncated replies, provider failures, providers out of quota) and fire
when it crosses a threshold with enough samples. A rule resolves once the value is back inside the
threshold by a 10 % margin, then waits for its cooldown before it can fire again. Open alerts show
as a banner in the dashboard and, optionally, as browser desktop notifications. Four default rules
are created on first start (`OBSERVATORY_ALERTS_DEFAULTS=0` skips them); `OBSERVATORY_ALERTS=0`
turns the evaluator off and `OBSERVATORY_ALERT_INTERVAL_SEC` (default 60) sets its period.

### Example: Ingest a trace

```bash
curl -X POST http://localhost:8000/v1/traces/batch \
  -H "Content-Type: application/json" \
  -d '{
    "spans": [{
      "trace_id": "demo-001",
      "name": "gpt-4o-call",
      "span_type": "llm",
      "start_time": "2025-01-01T00:00:00Z",
      "end_time": "2025-01-01T00:00:01Z",
      "status": "ok",
      "tokens_input": 150,
      "tokens_output": 50,
      "cost_usd": 0.000875
    }]
  }'
curl http://localhost:8000/v1/traces/demo-001
```

Field rules (`backend/app/ingest_validation.py`): timestamps are Unix epoch seconds or ISO 8601
with a time zone, between 1970 and 2100; `end_time` cannot precede `start_time`; `status` is
`unset`, `ok` or `error` (`unset` is never counted as an error); token counts and cost are not
negative; IDs are strings of up to 128 characters (UUIDs are stored as given, other IDs are
mapped to a stable UUID, so `demo-001` stays addressable). A span stored before it finished is
completed by its finished version; a finished span is never overwritten; retries are
idempotent. The `X-Observer-Spans` response header counts accepted, updated, duplicate and
conflicting spans. A trace's status, duration and name come from its root span (the span without
a parent) once all of its spans have arrived; invalid input is a 422 with the reason.

## Python SDK

```bash
pip install magic-lab-observer==0.3.0
```

For editable SDK development from a checkout:

```bash
python -m pip install "./sdk/python[openai,anthropic,langchain]"
```

See [First-time setup](docs/first-time-setup.md#3-instrument-an-application)
for package identities and integration examples.

```python
from llm_observatory import instrument, trace
from llm_observatory.tracer import Tracer

# Auto-instrument LLM libraries
instrument(openai=True, anthropic=True, langchain=True)

# Or trace functions manually
@trace(name="summarize")
def summarize(text: str) -> str:
    return openai.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": text}]
    )

# Or open a span as a block: spans started inside (model calls, agent helpers) nest under it
from llm_observatory import span

with span("turn", span_type="agent") as turn:
    turn.set_input({"text": question})
    reply = answer(question)
    turn.set_output({"text": reply})

# Custom tracer with OTLP exporter
tracer = Tracer(service_name="my-app")
from llm_observatory.exporters.otlp import OTLPExporter
tracer.add_exporter(OTLPExporter(endpoint="http://localhost:8000"))
```

### Agent outcomes from the SDK

`llm_observatory.agent` writes the agent span contract ([docs/agent-spans.md](docs/agent-spans.md)):

```python
from llm_observatory import agent, trace

@trace(name="turn", span_type="agent")
def answer(question):
    with agent.retrieval("kb") as r:
        r.found(len(passages), sources=[p.id for p in passages])
    with agent.gate("coverage") as g:
        if len(passages) < 2:
            g.stop("coverage_below_min")
            agent.close("abstain")
            return None
    ...
    agent.outcome("answered")
```

`Tracer(attributes={...})` adds attributes to every span (a commit, a task).

### Supported providers

| Provider   | Auto-instrument | Manual trace |
|------------|-----------------|--------------|
| OpenAI     | Yes             | Yes          |
| Meta (Muse Spark, Meta Model API) | Yes, with the OpenAI client | Yes |
| Llama and other local models via Ollama | Yes, with the OpenAI client | Yes |
| Anthropic  | Yes             | Yes          |
| LangChain  | Yes             | Yes          |
| Gemini     | Manual only     | Yes          |

## TypeScript SDK

**npm is not an installation channel for now.** The maintainers lost access to the npm account
that owns `@magic-lab-studio/observer`, so `0.2.0` and later were never published there and the registry still
serves an outdated `0.1.1` (no `service.name`, no `shutdown()`). Do not install it from npm; build
the package from source instead (Node.js 22.12 or newer). The import name is the same.

```bash
git clone --depth 1 https://github.com/Magic-Lab-Studio/observer.git
cd observer/sdk/typescript && npm ci && npm run build && npm pack
# then, in your project:
npm install /path/to/observer/sdk/typescript/magic-lab-studio-observer-0.3.0.tgz
```

```typescript
import { instrument, trace, asyncTrace, Tracer } from "@magic-lab-studio/observer";

// Auto-instrument
instrument({ openai: true, anthropic: true });

// Trace async functions
const result = await asyncTrace("summarize", async (span) => {
  const response = await openai.chat.completions.create({
    model: "gpt-4o",
    messages: [{ role: "user", content: text }],
  });
  span.attributes["model"] = "gpt-4o";
  return response;
});

// Custom tracer with OTLP exporter
const tracer = new Tracer({ serviceName: "my-app", environment: "production" }); // project and environment
import { OTLPExporter } from "@magic-lab-studio/observer";
tracer.addExporter(new OTLPExporter({ endpoint: "http://localhost:8000" }));

// Agent contract attributes (docs/agent-spans.md)
import { gateAttributes, closeAttributes } from "@magic-lab-studio/observer";
Object.assign(span.attributes, gateAttributes({ name: "coverage", status: "stop", reasonCodes: ["coverage_below_min"] }));
```

## CLI

```bash
pip install magic-lab-observer-cli==0.3.0
```

For editable CLI development from a checkout:

```bash
python -m pip install ./cli
```

```bash
# List traces from local SQLite
llm-observatory traces --db observatory.db

# Inspect a specific trace and its spans
llm-observatory inspect <trace-id>

# Show summary statistics
llm-observatory stats

# Export traces to JSON
llm-observatory export -o traces.json

# Import traces from JSON
llm-observatory import traces.json

# Dry-run import (preview only)
llm-observatory import traces.json --dry-run

# Run an evaluation
llm-observatory evaluate --trace-id abc123 --evaluator llm_judge

# Check server status
llm-observatory status
```

## Evaluation System

The default rubric (`backend/app/evaluators/rubrics/default.yaml`) combines deterministic criteria
with criteria an LLM judge scores:

| Criterion             | Weight | Scored by |
|-----------------------|--------|-----------|
| Latency               | 1.0    | threshold |
| Cost Efficiency       | 1.0    | threshold |
| Error Rate            | 1.5    | threshold |
| Token Usage           | 0.8    | threshold |
| Output Quality        | 2.0    | LLM judge |
| Instruction Following | 1.5    | LLM judge |
| Safety                | 2.5    | LLM judge |

There is no PASS without evidence: when a criterion cannot be judged (no judge configured, the judge
failed or answered an invalid level), the evaluation is `incomplete` with `passed: null`, lists the
skipped criteria with the reason, and is counted apart in the summary.

Configure the judge (off until configured; deterministic criteria never need it):

```bash
export OBSERVATORY_JUDGE_PROVIDER=openai   # openai | openai-compatible | meta | anthropic
export OPENAI_API_KEY=sk-...               # or OBSERVATORY_JUDGE_API_KEY
export OBSERVATORY_JUDGE_MODEL=gpt-4o      # default for openai
# openai-compatible (e.g. a local server, key optional):
# export OBSERVATORY_JUDGE_BASE_URL=http://127.0.0.1:11434/v1
```

A cloud judge reads the trace content it grades, so that content goes to the provider. Muse Spark
through the Meta Model API: [docs/meta.md](docs/meta.md).

Automatic operational-health evaluations (`manitos_turn@3` for the agent-runtime integration,
`generic_turn@1` for any other project) need no judge: they score how a trace ran, and answer
correctness stays `unknown`.

## Development

### Run tests

```bash
# Backend
cd backend && pytest

# Python SDK (install the openai and anthropic extras so the real-client tests run)
cd sdk/python && pytest

# TypeScript SDK
cd sdk/typescript && npx vitest run

# CLI
cd cli && pytest

# Dashboard (official Node 22.12+ build; some distribution builds lack TypeScript stripping)
cd dashboard && npm test

# Dashboard in a browser (Playwright): needs a backend at OBSERVER_API_URL (default :8000),
# ideally loaded with examples/orchestrator/run_bed.py; plants its own project `e2e`
cd dashboard && npx playwright install chromium && npm run build && npm run e2e

# End-to-end scenarios against a running backend
python scripts/agent_scenarios.py --endpoint http://127.0.0.1:8000
```

### Lint & typecheck

```bash
ruff check backend/ sdk/python/ cli/
cd sdk/typescript && npx tsc --noEmit
cd dashboard && npx tsc --noEmit
```

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                          LLM Observatory                            │
├──────────────┬──────────────┬───────────────┬───────────────────────┤
│  Python SDK  │ TypeScript   │    Backend    │     Dashboard         │
│  (pip)       │ SDK (npm)    │   (FastAPI)   │   (React + Vite)      │
│              │              │               │                       │
│  OpenAI      │  OpenAI      │  /v1/traces   │   Overview            │
│  Anthropic   │  Anthropic   │  /v1/evals    │   Traces              │
│  LangChain   │              │  /v1/analytics│   Trace Detail        │
│  OTLP export │  OTLP export │  WebSocket    │   Evaluations         │
└──────┬───────┴──────┬───────┴───────┬───────┴───────────┬───────────┘
       │              │               │                   │
       └──────────────┴───────────────┴───────────────────┘
                                     │
                          ┌──────────┴──────────┐
                          │     PostgreSQL      │
                          │   (or SQLite)       │
                          └─────────────────────┘
```

## License

Apache License 2.0 — see [LICENSE](LICENSE) for details.

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup,
verification, compatibility, and privacy requirements.
