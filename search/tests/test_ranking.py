"""Проверки ранжирования и того же пути вызовов, что у каталога FastAPI."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag.search import RecipeSearcher


def card(i, title, *items, category="", minutes=10):
    return dict(id=i, title=title, categories=[category], url=f"https://example.org/{i}",
                ingredients=[{"name": name, "amount": None} for name in items], total_time_minutes=minutes)


def ids(searcher, query, **kwargs):
    return [h["id"] for h in searcher.search(query, **kwargs)]


@pytest.mark.parametrize("mode", ["lemma", "stem", "none"])
def test_without_ingredients_and_count(mode):
    cards = [card(8, "Печенье", "Яйцо", "Мука"), card(1, "Печенье без яиц", "Мука", "Сахар"),
             card(7, "Печенье", "Белок яичный", "Мука"), card(4, "Печенье", "Мука", "Мед", minutes=60),
             card(5, "Печенье без яиц", "Желток", "Сахар")]
    s = RecipeSearcher.build(cards, mode)
    q = "печенье без яиц"
    assert ids(s, q, k=None) == [1, 4]
    assert set(ids(s, q, rank="bm25", k=None)) == {1, 4}
    assert ids(s, "печенье без куриных яиц", k=None) == [1, 4]
    assert s.select(q, k=1)["total"] == 2
    assert s.count(q) == {"any": 2, "all": 2}
    assert ids(s, q, filters={"max_total_time_minutes": 20}) == [1]
    assert ids(s, "без яиц") == []
    assert len(ids(s, "печенье")) == len(cards)


def test_several_exclusions_and_positive_after():
    s = RecipeSearcher.build([card(11, "Салат", "Лук репчатый", "Сыр"),
                              card(12, "Салат", "Сыр", "Майонез"),
                              card(13, "Салат", "Сыр", "Огурец"),
                              card(14, "Салат", "Огурец", "Редис")])
    for q in ["салат без лука и майонеза с сыром", "салат с сыром без лука, майонеза",
              "салат без лука без майонеза с сыром"]:
        assert ids(s, q, require_all=True) == [13]
        assert s.count(q) == {"any": 2, "all": 1}
        assert s.search(q)[0]["missing_ingredients"] == ["Огурец"]


def test_multiword_exclusion_is_one_ingredient():
    s = RecipeSearcher.build([card(1, "Каша", "Масло сливочное", "Рис"),
                              card(2, "Каша", "Масло растительное", "Сыр сливочный")])
    assert ids(s, "каша без сливочного масла") == [2]


def test_fields_break_bm25_ties():
    for cards, query in [
        ([card(1, "Рулет", "Салат", "Рис"), card(2, "Салат", "Фасоль", "Рис")], "салат рис"),
        ([card(1, "Рулет", "Рис", category="Сыр"), card(2, "Рулет", "Сыр", category="Рис")], "сыр"),
    ]:
        old = RecipeSearcher.build(cards, enhanced=False)
        new = RecipeSearcher.build(cards)
        assert ids(old, query) == [1, 2]
        assert ids(new, query) == [2, 1]
        assert ids(new, query, rank="bm25") == [1, 2]


def test_common_bonus_preserves_partial_matches():
    cards = [card(1, "Напиток", "Ягода", "Банан"), card(2, "Напиток", "Молоко", "Банан")]
    cards.extend(card(i, "Тесто", "Молоко", "Мука") for i in range(3, 10))
    query = "напиток с молоком и ягодами"
    old = RecipeSearcher.build(cards, enhanced=False)
    new = RecipeSearcher.build(cards)
    assert ids(old, query) == ids(new, query)


def test_persisted_index_uses_current_recipe_fields(tmp_path):
    from rag.bm25 import BM25Index

    cards = [card(0, "Рулет", "Салат", "Рис"), card(1, "Салат", "Фасоль", "Рис")]
    path = tmp_path / "index.pkl"
    RecipeSearcher.build(cards, enhanced=False).index.save(path)
    index = BM25Index.load(path)
    new = RecipeSearcher(cards, index, "lemma")
    old = RecipeSearcher(cards, index, "lemma", enhanced=False)
    assert ids(new, "салат рис") == [1, 0]
    assert ids(old, "салат рис") == [0, 1]


def test_catalog_after_rebuild_and_large_result():
    cards = [card(i, "Салат", "Рис", "Лук" if i % 2 else "Сыр") for i in range(250)]
    original = RecipeSearcher.build(cards)
    rebuilt = RecipeSearcher.build(cards + [card(300, "Салат без лука", "Рис", "Морковь")])
    query = "салат с рисом без лука"
    # RecipeCatalog хранит нормализатор базовой версии при смене активного индекса.
    terms = original.normalizer.tokens(query)
    ranked = rebuilt.index.search(terms, None, False, coverage_first=True)
    actual = [rebuilt.corpus[i]["id"] for i, _ in ranked]
    assert actual == ids(rebuilt, query, k=None)
    assert actual[:5] == ids(rebuilt, query)
    assert actual[0] == 300 and len(actual) == 126
    assert all(i % 2 == 0 for i in actual)
    assert len(original.index.search(terms, None, False, coverage_first=True)) == 125
