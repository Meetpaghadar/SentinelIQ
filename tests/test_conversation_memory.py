from unittest.mock import Mock
from uuid import uuid4

import pytest

from sentineliq.contracts import AuthorizationContext
from sentineliq.querying.memory import (
    ContextResolver,
    ConversationMemory,
    FollowupUnresolved,
    MemoryConflict,
    MemoryContext,
    MemoryUnavailable,
)


def authorization():
    return AuthorizationContext(
        tenant_id=uuid4(),
        user_id=uuid4(),
        permissions=frozenset({"knowledge:query"}),
    )


def test_standalone_question():
    result, used = ContextResolver.resolve(
        "Who owns Payment Gateway?",
        "What is the current MFA policy?",
    )

    assert result == "Who owns Payment Gateway?"
    assert used is False


@pytest.mark.parametrize(
    "followup",
    [
        "What about in 2025?",
        "How about in 2025?",
        "And in 2025?",
    ],
)
def test_year_followup(followup):
    result, used = ContextResolver.resolve(
        followup,
        "What is the current payment gateway MFA policy?",
    )

    assert result == ("What was the payment gateway MFA policy in 2025?")

    assert used is True


def test_followup_after_historical_question():
    result, used = ContextResolver.resolve(
        "What about in 2024?",
        "What was the payment gateway MFA policy in 2025?",
    )

    assert result == ("What was the payment gateway MFA policy in 2024?")

    assert used is True


@pytest.mark.parametrize(
    "question,previous",
    [
        ("What about in 2025?", None),
        ("What about in 2025?", "Who owns Payment Gateway?"),
        ("Tell me more", "What is the current policy?"),
        ("How about that?", "What is the current policy?"),
    ],
)
def test_ambiguous_followups_rejected(question, previous):
    with pytest.raises(FollowupUnresolved):
        ContextResolver.resolve(question, previous)


def test_missing_conversation_is_unavailable():
    session = Mock()
    session.scalar.return_value = None

    with pytest.raises(MemoryUnavailable):
        ConversationMemory.prepare(
            session=session,
            authorization=authorization(),
            question="List findings",
            conversation_id=uuid4(),
        )


def test_memory_requires_query_permission():
    session = Mock()

    with pytest.raises(PermissionError):
        ConversationMemory.prepare(
            session=session,
            authorization=AuthorizationContext(
                tenant_id=uuid4(),
                user_id=uuid4(),
            ),
            question="List findings",
            conversation_id=uuid4(),
        )

    session.scalar.assert_not_called()


def test_concurrent_update_is_rejected():
    session = Mock()
    session.scalar.return_value = None

    context = MemoryContext(
        conversation_id=uuid4(),
        revision=1,
        resolved_query="List findings",
        context_used=False,
    )

    with pytest.raises(MemoryConflict):
        ConversationMemory.save(
            session=session,
            authorization=authorization(),
            context=context,
            supported=True,
        )

    session.rollback.assert_called_once()
    session.commit.assert_not_called()


def test_new_memory_contains_only_query():
    session = Mock()

    def flush():
        conversation = session.add.call_args.args[0]
        conversation.id = uuid4()

    session.flush.side_effect = flush

    context = MemoryContext(
        conversation_id=None,
        revision=None,
        resolved_query="List findings",
        context_used=False,
    )

    ConversationMemory.save(
        session=session,
        authorization=authorization(),
        context=context,
        supported=True,
    )

    conversation = session.add.call_args.args[0]

    assert conversation.last_query == "List findings"
    assert not hasattr(conversation, "answer")
    assert not hasattr(conversation, "evidence")

    session.commit.assert_called_once()


def test_unsupported_answer_not_retained():
    session = Mock()

    def flush():
        conversation = session.add.call_args.args[0]
        conversation.id = uuid4()

    session.flush.side_effect = flush

    ConversationMemory.save(
        session=session,
        authorization=authorization(),
        context=MemoryContext(
            conversation_id=None,
            revision=None,
            resolved_query="Unknown enterprise question",
            context_used=False,
        ),
        supported=False,
    )

    conversation = session.add.call_args.args[0]

    assert conversation.last_query is None
