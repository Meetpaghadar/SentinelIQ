# SentinelIQ Backend Release ? v0.1

## Frozen backend checkpoint

5674019b82469e95b875b58869b59a76ce58631e

## Release classification

Enterprise knowledge intelligence reference implementation.
Portfolio demonstration release, not production-certified software.

## Implemented capabilities

- Multi-tenant authentication and RBAC
- Document-level access control
- Knowledge registry and version lifecycle
- Dense, sparse and hybrid retrieval
- Reciprocal rank fusion and LLM reranking
- Hierarchical parent-child retrieval
- Adaptive query routing using Jev
- Canonical evidence and citation verification
- Bounded corrective retrieval
- Temporal policy intelligence
- Multi-hop knowledge graph retrieval
- Restricted read-only SQL retrieval
- Authorization-aware conversation memory
- Public-only exact-query caching
- Deterministic bounded investigations
- Pattern-based prompt injection defenses
- Model and provider authorization
- Query execution telemetry
- Persistent PostgreSQL audit events
- Knowledge governance APIs
- Human review and simulated ticketing

## Recorded development benchmarks

| Metric | Result |
|---|---|
| Automated tests | 652 passed (user-reported) |
| Retrieval ablation | 220 evaluations |
| Hybrid baseline accuracy | 84.09% |
| Recall at 5 | 94.87% |
| MRR | 1.00 |
| nDCG at 5 | 0.9603 |
| Specialized database checks | 29/29 |
| Specialized live retrieval | 17/19 |
| Conversation database checks | 10/10 |
| Cache database checks | 25/25 |
| Exact-cache cold latency | 9798 ms |
| Exact-cache mean warm latency | 34 ms |
| Exact-cache speedup | 288.18x |
| Investigation supported steps | 4/4 |
| Investigation citations | 7 |
| Investigation client latency | 19988 ms |

Benchmarks were collected at different development checkpoints.
They are not a unified final-release or independent held-out evaluation.

## Architecture decisions

- Keep the modular monolith.
- Use PostgreSQL and pgvector as core infrastructure.
- Retain benchmark-selected hybrid retrieval defaults.
- Keep experimental query expansion disabled by default.
- Reject semantic answer reuse based on evaluation results.
- Use deterministic bounded orchestration for investigations.
- Restrict SQL to allowlisted query patterns.
- Fail closed when evidence cannot justify factual answers.

## Known limitations

- No comprehensive independent held-out evaluation.
- Full final-version live RAG regression pending.
- Limited temporal and conversational query grammar.
- Literal graph entity resolution.
- Restricted SQL vocabulary.
- Single-process public-only answer cache.
- No atomic concurrent revocation guarantee.
- Pattern-based injection detection is incomplete.
- Full populated cross-tenant red teaming pending.
- Dedicated read-only database credentials pending.
- Audit records are not tamper-proof.
- Governance mutation integration testing pending.
- Governance live smoke test not independently confirmed.
- Investigation history stores audit metadata, not full reports.
- Simulated ticketing does not integrate with external systems.
- Provider cost and token telemetry are incomplete.
- Physical derived-data deletion remains incomplete.
- Production-scale performance and load testing pending.

## Next phase

Frontend development, deployment validation,
CI/CD, documentation and portfolio demonstration.
