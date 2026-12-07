from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from sentineliq.contracts.knowledge import KnowledgeStatus
from sentineliq.ingestion.reprocessing import (
    reprocess_document_version,
)


def test_revoked_version_cannot_be_reprocessed():
    session = Mock()

    version = Mock()
    version.status = KnowledgeStatus.REVOKED.value

    session.get.return_value = version

    provider = Mock()

    with pytest.raises(
        PermissionError,
        match="Revoked document versions",
    ):
        reprocess_document_version(
            session,
            document_version_id=uuid4(),
            embedding_provider=provider,
        )

    provider.embed_documents.assert_not_called()

    session.execute.assert_not_called()

    session.commit.assert_not_called()


def test_missing_version_cannot_be_reprocessed():
    session = Mock()
    session.get.return_value = None

    provider = Mock()

    with pytest.raises(
        ValueError,
        match="Document version not found",
    ):
        reprocess_document_version(
            session,
            document_version_id=uuid4(),
            embedding_provider=provider,
        )

    provider.embed_documents.assert_not_called()


def test_revocation_blocks_before_source_parsing():
    session = Mock()

    version = Mock()
    version.status = KnowledgeStatus.REVOKED.value

    session.get.return_value = version

    provider = Mock()

    with patch("sentineliq.ingestion.reprocessing.parse_source") as parser:
        with pytest.raises(PermissionError):
            reprocess_document_version(
                session,
                document_version_id=uuid4(),
                embedding_provider=provider,
            )

        parser.assert_not_called()

    provider.embed_documents.assert_not_called()
