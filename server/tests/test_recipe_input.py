"""Правила общего модуля для формы и файла, без подключения к базе."""
import json

import pytest

from chef_server.rag_input import parse_jsonl, parse_recipe
from rag.corpus import clean_ingredient_name, parse_nutrition, parse_time

RECIPE = {"title": " Омлет   с сыром ", "url": "https://example.org/egg",
          "ingredients": [{"name": "Яйцо  куриное", "amount": "2   шт"}, {"name": "Сыр"}]}


def test_common_rules():
    assert clean_ingredient_name("Белок куриный") == "Белок"
    assert clean_ingredient_name("Куриное филе") == "Куриное филе"
    assert parse_time("43200 минут") == 43200
    assert parse_time("43201 минут") is None
    item, errors = parse_recipe(dict(RECIPE, total_time_minutes=43200,
                                     nutrition_per_100g={"kcal": 900, "protein_g": 100, "fat_g": 0}))
    assert not errors
    assert item["title"] == "Омлет с сыром"
    assert item["ingredients"][0] == {"name": "Яйцо", "amount": "2 шт"}
    assert item["nutrition_per_100g"] == {"kcal": 900, "protein_g": 100, "fat_g": 0, "carbs_g": None}
    assert parse_nutrition({"100 г блюда": {"kcal": 901, "protein": 1, "fats": 2, "carb": 3}})["kcal"] is None


@pytest.mark.parametrize("change,field", [
    ({"nutrition_per_100g": {"kcal": 900.1}}, "kcal"),
    ({"nutrition_per_100g": {"protein_g": 101}}, "protein_g"),
    ({"nutrition_per_100g": {"fat_g": 101}}, "fat_g"),
    ({"nutrition_per_100g": {"carbs_g": 101}}, "carbs_g"),
    ({"nutrition_per_100g": {"kcal": True}}, "kcal"),
    ({"nutrition_per_100g": {"kcal": 10**400}}, "kcal"),
    ({"total_time_minutes": 43201}, "total_time_minutes"),
    ({"total_time_minutes": 1.5}, "total_time_minutes"),
    ({"ingredients": RECIPE["ingredients"] + [{"name": "яйцо"}]}, "ingredients"),
])
def test_invalid_form_and_file(change, field):
    bad = {**RECIPE, **change}
    item, errors = parse_recipe(bad)
    assert item is None and field in errors[0]
    records, problems, count = parse_jsonl(json.dumps(RECIPE) + "\n\n" + json.dumps(bad))
    assert count == 2 and len(records) == 1
    assert problems[0]["line"] == 3 and field in problems[0]["message"]
    assert records[0][1]["total_time_minutes"] is None
    assert all(v is None for v in records[0][1]["nutrition_per_100g"].values())
