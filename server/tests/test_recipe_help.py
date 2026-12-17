import pytest

from chef_server.recipe_help import portion_advice


RECIPE = {
    "ingredients": [
        {"name": "Томат", "amount": "3 шт."},
        {"name": "Мука", "amount": "500 г"},
        {"name": "Соль", "amount": None},
    ]
}


@pytest.mark.parametrize(("question", "expected"), [
    ("а если помидоров 2?", "две трети порции (2/3)"),
    ("а если 2 помидора?", "две трети порции (2/3)"),
    ("У меня только 0,25 кг муки", "1/2 порции"),
    ("А если муки 250г?", "1/2 порции"),
    ("А если соли 5 г?", "нет однозначного количества"),
    ("А если муки 2?", "В каких единицах"),
    ("А если муки 250 мл?", "в тех же единицах"),
    ("А если огурцов 2?", "Уточните, какого ингредиента"),
    ("А если помидоров 0?", "подходящая замена"),
    ("Как долго готовить по рецепту?", None),
])
def test_portion_or_clarification(question, expected):
    reply = portion_advice(RECIPE, [], question)
    if expected is None:
        assert reply is None
    else:
        assert expected in reply


def test_followup_resolves_only_one_ingredient():
    history = [{"role": "user", "text": "Сколько помидоров нужно?"}]
    assert "2/3" in portion_advice(RECIPE, history, "А если 2?")
    history[-1]["text"] = "Сколько помидоров и муки?"
    assert "Уточните" in portion_advice(RECIPE, history, "А если 2?")
    variants = {"ingredients": RECIPE["ingredients"] + [{"name": "Томат черри", "amount": "6 шт"}]}
    assert "Уточните" in portion_advice(variants, [], "А если помидоров 2?")


def test_save_advice_without_a_source_and_replay(client_factory, fake_llm):
    api = client_factory()
    api.register_login("adapt@example.test")
    sel = api.post("/selections", {"products_text": "курица рис"}).json()
    recipe = api.post(f"/selections/{sel['selection_id']}/recipe", {"recipe_id": 1}).json()
    path = f"/conversations/{recipe['conversation_id']}/messages"
    question = {"text": "А если курицы 150 г?", "message_id": "half"}
    reply = api.post(path, question).json()
    assert reply["answer"].startswith("Совет по адаптации.") and "1/2 порции" in reply["answer"]
    assert reply["status"] == "answered" and reply["sources"] == []
    assert not fake_llm.requests
    replayed = api.post(path, question).json()
    assert replayed["answer"] == reply["answer"] and replayed["sources"] == []
    fake_llm.reply = {"answer": "Перловка заменит рис, но будет плотнее. Калорийность вырастет на 15%.",
                      "step_numbers": [1], "status": "answered", "kind": "advice"}
    reply = api.post(path, {"text": "Чем заменить рис?", "message_id": "replacement"}).json()
    assert reply["answer"] == "Совет по адаптации. Перловка заменит рис, но будет плотнее."
    assert reply["sources"] == []
