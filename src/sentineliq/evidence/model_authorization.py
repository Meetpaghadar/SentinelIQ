from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentineliq.contracts.knowledge import DataClassification
from sentineliq.contracts.policies import ModelExecutionPolicy
from sentineliq.models import Document
from sentineliq.retrieval.access import RetrievalAccessScope


class ModelAuthorizationError(PermissionError):
    pass


class ModelExecutionAuthorizer:
    def __init__(
        self,
        *,
        policies: Sequence[ModelExecutionPolicy],
    ) -> None:
        self._policies: dict[
            DataClassification,
            ModelExecutionPolicy,
        ] = {}

        for policy in policies:
            if policy.data_classification in self._policies:
                raise ValueError("Duplicate model execution policy")

            self._policies[policy.data_classification] = policy

    def authorize_classification(
        self,
        *,
        classification: str,
        provider: str,
        model: str,
    ) -> None:
        try:
            data_classification = DataClassification(classification)

        except ValueError as exc:
            raise ModelAuthorizationError("Unknown data classification") from exc

        policy = self._policies.get(data_classification)

        if policy is None:
            raise ModelAuthorizationError("No model execution policy configured")

        if provider not in policy.allowed_providers:
            raise ModelAuthorizationError("Model provider is not authorized")

        if model not in policy.allowed_models:
            raise ModelAuthorizationError("Model is not authorized")

    def restrict_scope(
        self,
        *,
        session: Session,
        tenant_id: UUID,
        access_scope: RetrievalAccessScope,
        provider: str,
        model: str,
    ) -> RetrievalAccessScope:
        if access_scope.tenant_id != tenant_id:
            raise ModelAuthorizationError("Model authorization tenant mismatch")

        if not access_scope.policies_resolved:
            raise ModelAuthorizationError("Model authorization requires resolved access policies")

        if access_scope.allowed_document_ids is None:
            raise ModelAuthorizationError("Model authorization requires explicit document scope")

        allowed_classifications = frozenset(
            classification.value
            for classification, policy in self._policies.items()
            if (provider in policy.allowed_providers and model in policy.allowed_models)
        )

        if access_scope.allowed_classifications is not None:
            allowed_classifications = allowed_classifications & access_scope.allowed_classifications

        if not allowed_classifications or not access_scope.allowed_document_ids:
            return replace(
                access_scope,
                allowed_classifications=allowed_classifications,
                allowed_document_ids=frozenset(),
            )

        statement = select(Document.id).where(
            Document.tenant_id == tenant_id,
            Document.id.in_(access_scope.allowed_document_ids),
            Document.classification.in_(allowed_classifications),
        )

        document_ids = frozenset(session.scalars(statement).all())

        # Never expand the original user authorization.
        document_ids = document_ids & access_scope.allowed_document_ids

        # Preserve the original knowledge snapshot and
        # any future retrieval scope attributes.
        return replace(
            access_scope,
            allowed_classifications=allowed_classifications,
            allowed_document_ids=document_ids,
        )


def build_model_execution_authorizer(
    *,
    generation_model: str,
    embedding_model: str,
    jev_model: str,
    allow_internal_external_processing: bool = False,
) -> ModelExecutionAuthorizer:
    providers = frozenset({"openai", "jev"})

    models = frozenset(
        {
            generation_model,
            embedding_model,
            jev_model,
        }
    )

    policies = [
        ModelExecutionPolicy(
            policy_id="public-external-models",
            version="1",
            data_classification=DataClassification.PUBLIC,
            allowed_providers=providers,
            allowed_models=models,
        ),
    ]

    if allow_internal_external_processing:
        policies.append(
            ModelExecutionPolicy(
                policy_id="internal-external-models",
                version="1",
                data_classification=DataClassification.INTERNAL,
                allowed_providers=providers,
                allowed_models=models,
            )
        )

    return ModelExecutionAuthorizer(
        policies=policies,
    )
