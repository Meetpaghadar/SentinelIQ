import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from sentineliq.contracts import AuthorizationContext
from sentineliq.models import Conversation
from sentineliq.querying.temporal import (
    TemporalMode,
    TemporalQueryInterpreter,
)

MEMORY_TTL = timedelta(hours=24)
MAX_QUERY_LENGTH = 5000

YEAR_FOLLOWUP = re.compile(
    r"^(?:what about|how about|and)\s+in\s+(20\d{2})[?.]?$",
    re.IGNORECASE,
)

FOLLOWUP_PREFIX = re.compile(
    r"^(?:what about|how about|and\b|tell me more|elaborate)",
    re.IGNORECASE,
)

CURRENT_POLICY_QUERY = re.compile(
    r"^what is the current (.+?)[?.]?$",
    re.IGNORECASE,
)

HISTORICAL_POLICY_QUERY = re.compile(
    r"^what was the (.+?) in (20\d{2})[?.]?$",
    re.IGNORECASE,
)


class MemoryUnavailable(RuntimeError):
    pass


class MemoryConflict(RuntimeError):
    pass


class FollowupUnresolved(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class MemoryContext:
    conversation_id: UUID | None
    revision: int | None
    resolved_query: str
    context_used: bool


class ContextResolver:
    @staticmethod
    def resolve(
        question: str,
        previous_query: str | None,
    ) -> tuple[str, bool]:

        question = " ".join(question.split())

        if not question:
            raise FollowupUnresolved("Question cannot be empty")

        if len(question) > MAX_QUERY_LENGTH:
            raise FollowupUnresolved("Question exceeds context budget")

        year = YEAR_FOLLOWUP.fullmatch(question)

        if year is None:
            if FOLLOWUP_PREFIX.match(question):
                raise FollowupUnresolved("Please restate the follow-up as a standalone question")

            return question, False

        if not previous_query:
            raise FollowupUnresolved("No previous topic is available")

        previous_query = " ".join(previous_query.split())

        current = CURRENT_POLICY_QUERY.fullmatch(previous_query)
        historical = HISTORICAL_POLICY_QUERY.fullmatch(previous_query)

        if current:
            topic = current.group(1)

        elif historical:
            topic = historical.group(1)

        else:
            raise FollowupUnresolved("Previous topic cannot be safely resolved")

        resolved = f"What was the {topic} in {year.group(1)}?"

        if len(resolved) > MAX_QUERY_LENGTH:
            raise FollowupUnresolved("Resolved query exceeds context budget")

        interpreted = TemporalQueryInterpreter().interpret(resolved)

        if interpreted.mode is not TemporalMode.PERIOD:
            raise FollowupUnresolved("Resolved temporal request is ambiguous")

        return resolved, True


class ConversationMemory:
    @staticmethod
    def prepare(
        *,
        session: Session,
        authorization: AuthorizationContext,
        question: str,
        conversation_id: UUID | None,
    ) -> MemoryContext:

        if not authorization.has_permission("knowledge:query"):
            raise PermissionError("Query permission is required")

        previous_query = None
        revision = None

        if conversation_id is not None:
            conversation = session.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.tenant_id == authorization.tenant_id,
                    Conversation.user_id == authorization.user_id,
                    Conversation.expires_at > datetime.now(timezone.utc),
                )
            )

            if conversation is None:
                raise MemoryUnavailable("Conversation unavailable")

            previous_query = conversation.last_query
            revision = conversation.revision

        resolved, context_used = ContextResolver.resolve(
            question,
            previous_query,
        )

        return MemoryContext(
            conversation_id=conversation_id,
            revision=revision,
            resolved_query=resolved,
            context_used=context_used,
        )

    @staticmethod
    def save(
        *,
        session: Session,
        authorization: AuthorizationContext,
        context: MemoryContext,
        supported: bool,
    ) -> UUID:

        if not authorization.has_permission("knowledge:query"):
            raise PermissionError("Query permission is required")

        now = datetime.now(timezone.utc)

        # Never persist generated answers or evidence.
        # Clear the topic if the answer was not supported.
        last_query = context.resolved_query if supported else None

        if context.conversation_id is None:
            conversation = Conversation(
                tenant_id=authorization.tenant_id,
                user_id=authorization.user_id,
                last_query=last_query,
                revision=1,
                created_at=now,
                updated_at=now,
                expires_at=now + MEMORY_TTL,
            )

            session.add(conversation)
            session.flush()

            conversation_id = conversation.id

            session.commit()

            return conversation_id

        statement = (
            update(Conversation)
            .where(
                Conversation.id == context.conversation_id,
                Conversation.tenant_id == authorization.tenant_id,
                Conversation.user_id == authorization.user_id,
                Conversation.revision == context.revision,
                Conversation.expires_at > now,
            )
            .values(
                last_query=last_query,
                revision=Conversation.revision + 1,
                updated_at=now,
                expires_at=now + MEMORY_TTL,
            )
            .returning(Conversation.id)
        )

        conversation_id = session.scalar(statement)

        if conversation_id is None:
            session.rollback()

            raise MemoryConflict("Conversation changed or expired")

        session.commit()

        return conversation_id

    @staticmethod
    def remove(
        *,
        session: Session,
        authorization: AuthorizationContext,
        conversation_id: UUID,
    ) -> bool:

        if not authorization.has_permission("knowledge:query"):
            raise PermissionError("Query permission is required")

        statement = (
            delete(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == authorization.tenant_id,
                Conversation.user_id == authorization.user_id,
            )
            .returning(Conversation.id)
        )

        removed = session.scalar(statement)

        session.commit()

        return removed is not None
