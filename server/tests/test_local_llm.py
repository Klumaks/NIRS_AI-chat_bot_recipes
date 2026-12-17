"""Отдельная проверка прогрева, общего срока запроса и неполных ответов."""
import asyncio

import httpx
import pytest

from chef_server.app import build_llm
from chef_server.config import Settings
from chef_server.llm import LLMUnavailable, parse_answer, select_steps
from conftest import RECIPES


def test_status_is_not_shown_in_text():
    raw = '{"answer":"Нет данных, поэтому status: insufficient_context","status":"insufficient_context"}'
    assert parse_answer(raw, 3) == ("insufficient_context", "Нет данных", [], False)


def test_long_recipe_keeps_original_step_numbers(fake_llm):
    recipe = dict(RECIPES[0], steps=["Смешать продукты. " * 30] * 40 + ["Выпекать 15 минут."])
    question = "Сколько времени требуется на шаге 41?"
    selected = select_steps(recipe, [], question, 5100)
    assert selected == {41}
    assert select_steps(recipe, [], "Что в первом шаге?", 5100) == {1}
    assert 41 in select_steps(recipe, [], "Как долго выпекать?", 5100)
    llm = build_llm(Settings(llm_provider="openai_compatible", llm_model="test", llm_context_chars=5100))
    llm._transport = httpx.MockTransport(fake_llm.handler)
    fake_llm.reply = {"answer": "15 минут", "step_numbers": [40, 41], "status": "answered"}
    assert llm.answer(recipe, [], question).step_numbers == [41]
    system = fake_llm.requests[0]["body"]["messages"][0]["content"]
    assert "41. Выпекать 15 минут." in system and len(system) + len(question) <= 5100
    fake_llm.reply = {"answer": "Выпекайте полчаса", "status": "answered", "step_numbers": [2]}
    result = llm.answer(recipe, [], question)
    assert result.step_numbers == [41] and "Выпекать 15 минут." in result.answer
    assert "полчаса" not in result.answer


def test_warmup_and_token_budget(fake_llm):
    settings = Settings(llm_provider="openai_compatible", llm_model="test", llm_max_tokens=96)
    llm = build_llm(settings)
    llm._transport = httpx.MockTransport(fake_llm.handler)
    llm.warmup()
    llm.answer(RECIPES[0], [], "Сколько минут?")
    assert [r["body"]["max_tokens"] for r in fake_llm.requests] == [1, 96]
    assert RECIPES[0]["title"] not in str(fake_llm.requests[0])


def test_deadline_cancels_stalled_generation():
    cancelled = []

    async def stalled(request):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    llm = build_llm(Settings(llm_provider="openai_compatible", llm_model="test", llm_timeout_s=0.1))
    llm._transport = httpx.MockTransport(stalled)
    with pytest.raises(LLMUnavailable, match="LLM_TIMEOUT"):
        llm.answer(RECIPES[0], [], "Сколько минут?")
    assert cancelled == [True]


def test_partial_generation_not_saved(client_factory, app):
    def incomplete(request):
        return httpx.Response(200, json={"choices": [{"finish_reason": "length",
                                                      "message": {"content": "Незавершённый"}}]})

    app.state.llm._transport = httpx.MockTransport(incomplete)
    api = client_factory()
    api.register_login("limit@example.test")
    sel = api.post("/selections", {"products_text": "курица рис"}).json()
    recipe = api.post(f"/selections/{sel['selection_id']}/recipe", {"recipe_id": 1}).json()
    r = api.post(f"/conversations/{recipe['conversation_id']}/messages", {"message_id": "cut", "text": "Время?"})
    assert r.status_code == 503
    assert "Незавершённый" not in api.get("/chats/" + sel["chat_id"]).text
