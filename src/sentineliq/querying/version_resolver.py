import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentineliq.models import Document, DocumentVersion
from sentineliq.retrieval.access import (
    RetrievalAccessScope,
    build_access_predicates,
    build_version_predicates,
)


class VersionResolutionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ResolvedDocumentVersion:
    document_id: UUID
    document_title: str
    version_numbers: tuple[int, ...]


class DocumentVersionResolver:
    def resolve(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        query: str,
        access_scope: RetrievalAccessScope,
        version_numbers: tuple[int, ...] = (),
        previous: bool = False,
    ) -> ResolvedDocumentVersion:
        if access_scope.tenant_id != tenant_id:
            raise PermissionError("Version resolution tenant mismatch")

        if not access_scope.policies_resolved:
            raise PermissionError("Version resolution requires resolved policies")

        if access_scope.allowed_document_ids is None:
            raise PermissionError("Version resolution requires explicit document scope")

        if not access_scope.allowed_document_ids:
            raise VersionResolutionError("No eligible document identified")

        if previous and version_numbers:
            raise ValueError("Previous and explicit versions are mutually exclusive")

        if not previous and not version_numbers:
            raise ValueError("Version selection is required")

        if any(
            isinstance(number, bool) or not isinstance(number, int) or number < 1
            for number in version_numbers
        ):
            raise ValueError("Version numbers must be positive integers")

        if len(version_numbers) > 2:
            raise ValueError("A maximum of two versions is supported")

        statement = select(
            Document.id,
            Document.title,
        ).where(*build_access_predicates(access_scope))

        rows = session.execute(statement).all()

        normalized_query = self._normalize(query)

        matches: list[tuple[UUID, str]] = []

        for document_id, title in rows:
            if document_id not in access_scope.allowed_document_ids:
                raise PermissionError("Document is outside authorized scope")

            normalized_title = self._normalize(title)

            if not normalized_title:
                continue

            pattern = r"(?<!\w)" + re.escape(normalized_title) + r"(?!\w)"

            if re.search(pattern, normalized_query):
                matches.append((document_id, title))

        if len(matches) != 1:
            raise VersionResolutionError("Document identity is missing or ambiguous")

        document_id, document_title = matches[0]

        if previous:
            version_numbers = (
                self._resolve_previous(
                    session=session,
                    document_id=document_id,
                    access_scope=access_scope,
                ),
            )

        return ResolvedDocumentVersion(
            document_id=document_id,
            document_title=document_title,
            version_numbers=tuple(dict.fromkeys(version_numbers)),
        )

    @staticmethod
    def _resolve_previous(
        *,
        session: Session,
        document_id: UUID,
        access_scope: RetrievalAccessScope,
    ) -> int:
        statement = (
            select(DocumentVersion)
            .join(
                Document,
                DocumentVersion.document_id == Document.id,
            )
            .where(
                Document.id == document_id,
                *build_access_predicates(access_scope),
                *build_version_predicates(access_scope),
            )
            .limit(2)
        )

        current_versions = session.scalars(statement).all()

        if len(current_versions) != 1:
            raise VersionResolutionError("Current version is missing or ambiguous")

        current = current_versions[0]

        if current.parent_version_id is None:
            raise VersionResolutionError("No previous version exists")

        predecessor_statement = (
            select(DocumentVersion)
            .join(
                Document,
                DocumentVersion.document_id == Document.id,
            )
            .where(
                Document.id == document_id,
                DocumentVersion.id == current.parent_version_id,
                DocumentVersion.status.in_(["superseded", "expired"]),
                DocumentVersion.version_number < current.version_number,
                *build_access_predicates(access_scope),
            )
        )

        predecessor = session.scalar(predecessor_statement)

        if predecessor is None:
            raise VersionResolutionError("No eligible previous version exists")

        return predecessor.version_number

    @staticmethod
    def _normalize(value: str) -> str:
        return " ".join(value.casefold().split())
