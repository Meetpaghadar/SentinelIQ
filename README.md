# SentinelIQ

**Enterprise Knowledge Intelligence & Evidence-Verified RAG Platform**

SentinelIQ is a multi-tenant AI knowledge intelligence platform designed to transform enterprise documents, historical policies, knowledge graphs and structured records into grounded, permission-aware and auditable answers.

Unlike conventional RAG systems, SentinelIQ combines multiple retrieval strategies, semantic evidence verification, temporal reasoning and bounded agentic investigations within a unified backend architecture.

## Engineering Highlights

| Metric | Development benchmark |
|---|---:|
| Automated regression tests passed | 652 |
| Retrieval ablation evaluations | 220 |
| Hybrid RAG baseline accuracy | 84.09% |
| Recall@5 | 94.87% |
| Mean Reciprocal Rank | 1.00 |
| nDCG@5 | 0.9603 |
| Exact-query cache speedup | 288.18× |
| Specialized retrieval database checks | 29/29 |
| Cache authorization and freshness checks | 25/25 |
| Supported investigation sections | 4/4 |

Results were collected across different development checkpoints and are not production-scale or independent final-release benchmarks.

## Core Capabilities

### Intelligent Retrieval

- Dense vector and sparse lexical retrieval
- Hybrid search with Reciprocal Rank Fusion
- LLM-based reranking
- Hierarchical parent-child chunk retrieval
- Adaptive query routing using Jev
- Bounded Corrective RAG (CRAG)

### Enterprise Intelligence

- Temporal RAG for historical and current knowledge
- GraphRAG for relationship and ownership discovery
- Restricted SQL retrieval for structured records
- Multi-strategy agentic investigations
- Authorization-aware conversation memory

### Evidence and Trust

- Canonical evidence representation
- Semantic answer verification
- Citation and document provenance validation
- Conflict detection and trust-state classification
- Controlled abstention when evidence is insufficient

### Security and Governance

- JWT authentication and role-based access control
- Tenant and document-level authorization
- Knowledge lifecycle and version management
- Pattern-based prompt injection defenses
- Model and provider authorization
- Persistent audit trails and simulated human-review tickets

### Performance and Observability

- Authorization-aware exact-query caching
- Retrieval and generation latency tracking
- Model token usage telemetry
- Routing and verification metrics
- Structured logging and correlation IDs

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI |
| Database | PostgreSQL, pgvector |
| ORM and migrations | SQLAlchemy, Alembic |
| Embeddings | OpenAI |
| Generation | OpenAI |
| Adaptive decisions and verification | Jev |
| Authentication | JWT, Argon2 |
| Testing | Pytest |
| Code quality | Ruff, Pyright |
| Infrastructure | Docker, Docker Compose |
| Continuous integration | GitHub Actions |

## System Architecture

```mermaid
flowchart TD
    U[API Client / Swagger UI] --> A[FastAPI]
    A --> B[Authentication and RBAC]
    B --> C[Query Intelligence]
    C --> M[Conversation Memory]
    M --> K[Exact Answer Cache]
    K -->|Miss or bypass| R[Adaptive Query Router]

    R --> H[Hybrid Retrieval]
    R --> T[Temporal Retrieval]
    R --> G[Graph Retrieval]
    R --> S[Restricted SQL Retrieval]

    H --> E[Evidence Engine]
    T --> E
    G --> E
    S --> E

    E --> L[Grounded Generation]
    L --> V[Semantic Verification]
    V -->|Correction required| E
    V --> O[Cited Answer and Trust State]
    K -->|Eligible cache hit| O

    O --> AU[Audit Trail]
    AU --> U

    DB[(PostgreSQL + pgvector)] --- H
    DB --- T
    DB --- G
    DB --- S
    DB --- AU
```

Conceptual architecture. Corrective retrieval is bounded, and cache reuse is restricted by authorization and freshness checks.

## Knowledge Ingestion Pipeline

```mermaid
flowchart LR
    A[Source Documents] --> B[Parsing]
    B --> C[Knowledge Registry]
    C --> D[Versioning]
    D --> E[Hierarchical Chunking]
    E --> F[Embeddings]
    F --> G[(PostgreSQL + pgvector)]
```

The knowledge registry serves as the canonical source for document identity, classification, authorization and version lifecycle.

## Retrieval Evaluation

Five retrieval configurations were evaluated across a 44-question development dataset.

| Configuration | Accuracy | Mean latency |
|---|---:|---:|
| Hybrid baseline | 84.09% | 5.19s |
| Query rewriting | 79.55% | 5.93s |
| Multi-query | 81.82% | 8.43s |
| HyDE | 79.55% | 8.20s |
| RAG Fusion | 79.55% | 9.33s |

The hybrid baseline was retained because the experimental alternatives did not improve answer accuracy and introduced additional latency.

Semantic answer reuse was also evaluated and rejected due to unsafe similarity matches and insufficient recall at conservative thresholds.

## Cache Performance

| Execution | Observed latency |
|---|---:|
| Cold request | 9,798 ms |
| Mean warm request | 34 ms |
| Speedup | 288.18× |
| Latency reduction | 99.65% |

Measured using one cold request and five warm requests. The cache is restricted to eligible public knowledge and disabled by default.

## Example Investigation

The synthetic Apex Financial audit workflow demonstrates four retrieval strategies in a single investigation:

1. Retrieve the current Payment Gateway Access Control Policy.
2. Retrieve the historical policy applicable in 2025.
3. Identify the responsible system owner through graph relationships.
4. Retrieve open audit findings using restricted SQL.

Each section is independently evaluated against its supporting evidence. Unsupported sections are withheld rather than presented as verified findings.

## Getting Started

### Prerequisites

- Python 3.10 or compatible newer version
- Docker and Docker Compose
- OpenAI credentials for model execution
- Jev credentials for semantic verification

### Docker Deployment

```bash
git clone https://github.com/Meetpaghadar/SentinelIQ.git
cd SentinelIQ

cp .env.example .env
```

Configure the environment file, including a strong JWT secret and any required provider credentials.

```bash
docker compose up -d --build --wait
docker compose ps
```

The application applies database migrations before starting.

- Swagger UI: http://localhost:8010/docs
- Health: http://localhost:8010/health
- Readiness: http://localhost:8010/ready

A fresh database requires tenant, user, role and knowledge provisioning before authenticated RAG demonstrations can be executed. Fully automated demonstration provisioning is not yet included.

### Local Development

```bash
python -m venv .venv
pip install -e ".[dev]"
python -m alembic upgrade head
python -m sentineliq.cli serve
```

Activate the virtual environment and configure the database URL before running the application.

### Quality Gates

```bash
python -m ruff check .
python -m ruff format --check .
python -m pyright
python -m pytest -q
```

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| GET | /health | Application health |
| GET | /ready | Database readiness |
| POST | /api/v1/auth/login | Authenticate user |
| GET | /api/v1/me | Current identity |
| POST | /api/v1/query | Execute knowledge query |
| POST | /api/v1/investigations | Execute audit workflow |
| DELETE | /api/v1/conversations/{id} | Delete conversation context |
| GET | /api/v1/admin/documents | Authorized knowledge inventory |
| GET | /api/v1/admin/documents/{id}/versions | Version history |
| POST | /api/v1/admin/versions/{id}/revoke | Revoke knowledge version |
| PUT | /api/v1/admin/documents/{id}/policy | Update access policy |
| GET | /api/v1/admin/audit-events | Audit history |
| GET | /api/v1/admin/providers | Provider configuration |
| POST | /api/v1/admin/investigations/{id}/review | Human review |

Administrative operations require explicit permissions.

## Demonstration Queries

With the synthetic Apex Financial dataset provisioned:

- What is the current Payment Gateway Access Control Policy?
- What was the Payment Gateway Access Control Policy in 2025?
- Who owns Payment Gateway?
- Which team owns the system audited by AUD-2026-014?
- List open findings for audit AUD-2026-014.

## Engineering Principles

- Authorization before retrieval and generation.
- Evidence before factual answer release.
- Measured improvements over unnecessary complexity.
- Canonical knowledge with derived retrieval representations.
- Bounded agents rather than unrestricted autonomy.
- Explicit uncertainty rather than unsupported answers.
- Observable, testable and modular architecture.

## Project Status

**V0.1 Preview — Backend Reference Implementation**

The core backend, retrieval experiments, evidence engine, governance APIs and local Docker deployment are implemented.

Known limitations include:

- Final administrator permission and authenticated deployment validation pending.
- Independent held-out evaluation pending.
- Restricted SQL and temporal query vocabulary.
- Single-process, public-only answer cache.
- Incomplete production security and concurrency hardening.
- Incomplete automated demonstration provisioning.
- Frontend and interactive engineering showcase deferred.

## Documentation

- `SENTINELIQ_MASTER_IMPLEMENTATION.md` — Master architecture
- `docs/BACKEND_RELEASE.md` — Frozen backend scope
- `docs/adr/` — Architecture decision records
- `artifacts/` — Development benchmark results

## Author

Developed as an enterprise AI and data engineering reference project.

SentinelIQ demonstrates evaluation-driven RAG engineering, knowledge governance, secure retrieval and evidence-based enterprise intelligence.