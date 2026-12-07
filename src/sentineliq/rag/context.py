from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sentineliq.contracts.evidence import Evidence
from sentineliq.evidence.adapter import EvidenceAdapter
from sentineliq.evidence.engine import EvidenceEngine
from sentineliq.retrieval.access import RetrievalAccessScope
from sentineliq.retrieval.models import RetrievalResult


@dataclass(frozen=True, slots=True)
class ContextItem:
    number: int
    result: RetrievalResult
    rendered: str


@dataclass(frozen=True, slots=True)
class AssembledContext:
    text: str
    items: tuple[ContextItem, ...]


@dataclass(frozen=True, slots=True)
class CanonicalContextItem:
    number: int
    evidence: Evidence
    rendered: str


@dataclass(frozen=True, slots=True)
class CanonicalContext:
    text: str
    items: tuple[CanonicalContextItem, ...]

    @property
    def evidence(self) -> tuple[Evidence, ...]:
        return tuple(item.evidence for item in self.items)


class ContextAssembler:
    def assemble(
        self,
        results: list[RetrievalResult],
    ) -> AssembledContext:
        items: list[ContextItem] = []
        rendered_sections: list[str] = []

        for number, result in enumerate(
            results,
            start=1,
        ):
            rendered = "\n".join(
                [
                    f"[{number}]",
                    f"Document: {result.document_title}",
                    f"Version: {result.version_number}",
                    f"Page: {result.page_number}",
                    f"Retrieval: {result.retrieval_method}",
                    "Evidence:",
                    result.content,
                ]
            )

            items.append(
                ContextItem(
                    number=number,
                    result=result,
                    rendered=rendered,
                )
            )

            rendered_sections.append(rendered)

        return AssembledContext(
            text="\n\n".join(rendered_sections),
            items=tuple(items),
        )

    def assemble_authorized(
        self,
        *,
        results: Sequence[RetrievalResult],
        tenant_id: UUID,
        access_scope: RetrievalAccessScope,
    ) -> CanonicalContext:
        evidence = EvidenceAdapter().build(
            results=results,
            tenant_id=tenant_id,
            access_scope=access_scope,
        )

        return self.assemble_evidence(
            tenant_id=tenant_id,
            evidence=evidence,
        )

    def assemble_evidence(
        self,
        *,
        tenant_id: UUID,
        evidence: Sequence[Evidence],
    ) -> CanonicalContext:
        assessment = EvidenceEngine().assess(
            tenant_id=tenant_id,
            evidence=evidence,
        )

        items: list[CanonicalContextItem] = []

        for number, item in enumerate(
            assessment.evidence,
            start=1,
        ):
            title = item.provenance.get(
                "document_title",
                "Unknown document",
            )

            version = item.provenance.get(
                "version_number",
                "Unknown version",
            )

            retrieval_method = item.provenance.get(
                "retrieval_method",
                item.retrieval_method.value,
            )

            metadata = [
                f"[{number}]",
                f"Document: {title}",
                f"Version: {version}",
                f"Page: {item.page_number}",
                f"Retrieval: {retrieval_method}",
            ]
            if item.provenance.get("temporal_targets"):
                metadata.extend(
                    [
                        f"Document ID: {item.document_id}",
                        f"Version ID: {item.version_id}",
                        f"Effective from: {item.provenance.get('effective_from')}",
                        f"Effective until (exclusive): {item.provenance.get('effective_until')}",
                        f"Version status: {item.provenance.get('version_status')}",
                        f"Temporal targets: {item.provenance.get('temporal_targets')}",
                    ]
                )
            rendered = "\n".join([*metadata, "Evidence:", item.excerpt])

            items.append(
                CanonicalContextItem(
                    number=number,
                    evidence=item,
                    rendered=rendered,
                )
            )

        return CanonicalContext(
            text="\n\n".join(item.rendered for item in items),
            items=tuple(items),
        )
