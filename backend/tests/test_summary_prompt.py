"""What the model gets for a case summary (AI-3, AI-4)."""

import pytest

from app.models import Message
from app.models.enums import MessageStatus, SenderType
from app.services.llm import count_messages_tokens
from app.services.summaries import build_summary_prompt

QUESTION = "لطفاً بفرمایید آیا نشانهٔ خاصی روی آن بود و کجای ماشین جا ماند؟"


def chat(*rows: tuple[SenderType, str]) -> list[Message]:
    return [
        Message(id=number, case_id=1, sender_type=sender, body=body, status=MessageStatus.COMPLETE)
        for number, (sender, body) in enumerate(rows, start=1)
    ]


def test_short_chat_is_one_text_that_the_model_has_to_summarize():
    messages = chat((SenderType.PASSENGER, "کیس مشکی"), (SenderType.ASSISTANT, QUESTION))
    system, text = build_summary_prompt(messages)
    assert (system.role, text.role) == ("system", "user")
    assert text.content == f"Passenger: کیس مشکی\nAssistant: {QUESTION}"


@pytest.mark.parametrize("rounds", [1, 3, 30])
def test_long_chat_keeps_the_strap_and_the_new_colour(rounds: int):
    middle = [
        (SenderType.ASSISTANT, QUESTION),
        (SenderType.PASSENGER, "فکر کنم روی صندلی عقب بود، ولی مطمئن نیستم."),
    ] * rounds
    messages = chat(
        (SenderType.PASSENGER, "کیس مشکی است و یک بند پارچه‌ای دارد."),
        *middle,
        (SenderType.PASSENGER, "ببخشید اشتباه گفتم، رنگ کیس سرمه‌ای است."),
        *middle,
        (SenderType.ASSISTANT, QUESTION),
    )
    prompt = build_summary_prompt(messages)
    assert count_messages_tokens(prompt) <= 180
    assert prompt[-1].role == "user"
    assert "بند پارچه‌ای" in prompt[-1].content
    assert "سرمه‌ای" in prompt[-1].content
