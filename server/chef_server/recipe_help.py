"""Расчёт пропорций из снимка рецепта для однозначных вопросов о запасах."""
from __future__ import annotations

import re
from fractions import Fraction


ADVICE_LABEL = "Совет по адаптации"
NUMBER = r"\d{1,7}(?:[.,]\d{1,4}|/\d{1,4})?"
UNITS = {
    "шт": ("count", 1), "штука": ("count", 1), "штуки": ("count", 1), "штук": ("count", 1),
    "г": ("mass", 1), "гр": ("mass", 1), "кг": ("mass", 1000),
    "мл": ("volume", 1), "л": ("volume", 1000),
    "ч. л": ("teaspoon", 1), "ст. л": ("tablespoon", 1),
    "стак": ("cup", 1), "стакан": ("cup", 1), "стакана": ("cup", 1), "стаканов": ("cup", 1),
}
COMPACT_UNITS = {key.replace(" ", ""): entry for key, entry in UNITS.items()}
UNIT = "|".join(re.escape(unit).replace(r"\ ", r"\s*") for unit in sorted(UNITS, key=len, reverse=True))


def _amount_pattern(prefix: str = "") -> str:
    return rf"(?P<{prefix}number>{NUMBER})(?:\s*(?P<{prefix}unit>{UNIT})\.?(?![а-яa-z]))?"


RECIPE_AMOUNT = re.compile(_amount_pattern())
STOCK_PREFIX = re.compile(r"^(?:(?:а|что)\s+)?(?:если\b|у меня\b|есть\s+только\b|только\b)\s*")
STOCK_QUESTION = re.compile(
    rf"(?:{_amount_pattern()}\s*(?P<after>[а-яa-z][а-яa-z\s-]*?)?|"
    rf"(?P<before>[а-яa-z][а-яa-z\s-]*?)\s+{_amount_pattern('trailing_')})"
)
QUALIFIER = re.compile(r"\b(?:у меня|есть|только|всего|осталось|остались)\b")


def adaptation_advice(answer: str) -> str:
    if answer.casefold().startswith(ADVICE_LABEL.casefold()):
        answer = answer[len(ADVICE_LABEL):].lstrip(" :.—\n")
    return f"{ADVICE_LABEL}. {answer}"


def _quantity(number: str, unit: str | None) -> tuple[Fraction, str] | None:
    try:
        value = Fraction(number.replace(",", "."))
    except (ValueError, ZeroDivisionError):
        return None
    dimension, scale = COMPACT_UNITS[re.sub(r"\s+", "", unit)] if unit else UNITS["шт"]
    return value * scale, dimension


def _mention_matches(terms, ingredients: list[dict], text: str, *, phrase: bool) -> list[int]:
    tokens = terms(text)
    if not tokens:
        return []
    matches = []
    for i, ingredient in enumerate(ingredients):
        name = terms(ingredient["name"])
        if not name:
            continue
        if phrase:
            matches_ingredient = set(tokens) <= set(name)
        else:
            matches_ingredient = any(tokens[j:j + len(name)] == name for j in range(len(tokens)))
        if matches_ingredient:
            matches.append(i)
    return matches


def portion_advice(recipe: dict, history: list[dict], question: str) -> str | None:
    """Вернуть расчёт или уточнение. Для других типов вопросов используется Qwen."""
    text = question.lower().replace("ё", "е").strip()
    prefix = STOCK_PREFIX.match(text)
    if not prefix:
        return None
    stock = QUALIFIER.sub(" ", text[prefix.end():]).strip().rstrip("?.! ")
    found = STOCK_QUESTION.fullmatch(stock)
    if not found:
        return None
    number = found["number"] or found["trailing_number"]
    unit = found["unit"] or found["trailing_unit"]
    name = (found["before"] or found["after"] or "").strip()

    from rag.text import get_normalizer
    terms = get_normalizer("lemma").tokens
    ingredients = recipe.get("ingredients", [])
    matches = _mention_matches(terms, ingredients, name, phrase=True)
    if not name:
        last_question = next((message["text"] for message in reversed(history) if message["role"] == "user"), "")
        matches = _mention_matches(terms, ingredients, last_question, phrase=False)
    if len(matches) != 1:
        return "Уточните, какого ингредиента столько и в каких единицах."
    ingredient = ingredients[matches[0]]
    label = ingredient["name"]
    declared = RECIPE_AMOUNT.fullmatch((ingredient.get("amount") or "").lower().strip())
    if not declared:
        return f"Для «{label}» в рецепте нет однозначного количества. Уточните исходное количество и единицу измерения."
    available = _quantity(number, unit)
    original = _quantity(declared["number"], declared["unit"])
    if not unit and declared["unit"] and original and original[1] != "count":
        return f"В каких единицах у вас «{label}»? В рецепте указано {ingredient['amount']}."
    if not original or not original[0] or not available or available[1] != original[1]:
        return f"Уточните количество «{label}» в тех же единицах, что и в рецепте ({ingredient['amount']})."
    if not available[0]:
        return f"Уточните, есть ли подходящая замена для «{label}» среди ваших продуктов."
    ratio = available[0] / original[0]
    if ratio >= 1:
        return f"Этого количества «{label}» достаточно для исходной порции."
    fraction = str(ratio) if ratio.denominator <= 12 else f"около {float(ratio) * 100:.3g} %".replace(".", ",")
    portion = fraction + (" порции" if ratio.denominator <= 12 else " исходного объёма")
    if ratio == Fraction(2, 3):
        portion = "две трети порции (2/3)"
    return (f"Приготовьте {portion}. Возьмите такую же долю каждого из остальных ингредиентов "
            "с указанным количеством. Продукты с пометкой „по вкусу“ добавляйте по вкусу.")
