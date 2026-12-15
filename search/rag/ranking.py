"""Правила поиска рецептов. Индекс и формула BM25 остаются общими для обоих вариантов."""
from __future__ import annotations

import heapq
import re
from functools import lru_cache

from .text import Normalizer

# Ограничиваем обработку полей для широких запросов. Исключения действуют на всю выдачу.
WINDOW = 100
COMMON_SHARE = 0.15
DISHES = ("салат", "суп", "борщ", "плов", "десерт", "закуска", "соус", "коктейль",
          "пирог", "печенье", "торт", "гарнир", "каша", "запеканка", "напиток",
          "блины", "оладьи", "выпечка", "пицца", "котлета", "омлет", "сырники")
# «без сахара и яиц, с бананом»; положительная часть может идти после ограничения.
WITHOUT = re.compile(r"\bбез\s+(.+?)(?=\s+\b(?:с|со|из|на|для|под|в|без)\b|[.;!?]|$)", re.I)
SEPARATOR = re.compile(r"[,/]+|\b(?:и|или)\b", re.I)


class QueryTokens(list):
    """Итерация и set() возвращают только положительные термы, в том числе для «Не хватает»."""

    def __init__(self, positive, excluded):
        super().__init__(positive)
        self.excluded = tuple(excluded)


class QueryNormalizer:
    def __init__(self, base: Normalizer):
        self.base = base
        self.mode = base.mode
        self.word = base.word

    def tokens(self, text: str) -> QueryTokens:
        excluded = []

        def collect(match):
            for phrase in SEPARATOR.split(match.group(1)):
                # «лука» словарь может разобрать как имя собственное, «яиц» теряет основу в stem.
                phrase = re.sub(r"\bлука\b", "лук", phrase, flags=re.I)
                phrase = re.sub(r"\b(?:яиц|яйца|яйцами)\b", "яйцо", phrase, flags=re.I)
                phrase = re.sub(r"\bкурин(?:ых|ые|ого|ое)\s+яйцо\b", "яйцо", phrase, flags=re.I)
                terms = frozenset(self.base.tokens(phrase))
                if terms:
                    excluded.append(terms)
            return " "

        positive = WITHOUT.sub(collect, text)
        return QueryTokens(self.base.tokens(positive), excluded)


class RecipeRanking:
    def __init__(self, corpus, norm: Normalizer, index):
        self.corpus = corpus
        self.norm = norm
        self.dishes = {norm.word(w) for w in DISHES}
        self.common = {w for w, docs in index.postings.items() if len(docs) >= COMMON_SHARE * index.N}
        egg = norm.word("яйцо")
        egg_parts = {norm.word(w) for w in ("белок", "желток", "яичный", "яйца", "яиц")}

        plant = {norm.word("соевый"), norm.word("растительный")}

        @lru_cache(maxsize=16384)
        def ingredient(name):
            words = frozenset(norm.tokens(name))
            if words & egg_parts and not words & plant:
                words = words | {egg}
            return words

        self.ingredient = ingredient

    def allowed(self, doc, excluded):
        return not any(group <= self.ingredient(item["name"])
                       for item in self.corpus[doc]["ingredients"] for group in excluded)

    def top(self, scores, query, counts, base_key, k):
        dishes = self.dishes.intersection(query)
        frequent = self.common.intersection(query) - dishes
        excluded = getattr(query, "excluded", ())
        positive = set(query)
        adjust = dishes or frequent
        if excluded:
            # Формулировка в названии служит подтверждением только после проверки состава.
            normalize = QueryNormalizer(self.norm)

            def explicit_key(hit):
                d, score = hit
                title = self.corpus[d]["title"]
                explicit = 0
                if "без" in title.lower():
                    explicit = len(set(excluded).intersection(normalize.tokens(title).excluded))
                return -counts[d], -explicit, -score, d

            base_key = explicit_key

        if k is None:
            hits = sorted(scores.items(), key=base_key)
        else:
            size = max(k, WINDOW) if adjust else k
            hits = heapq.nsmallest(size, scores.items(), key=base_key)
        if not adjust:
            return hits

        # В пределах одного покрытия предпочитаем подтверждение в нужном поле.
        def key(hit):
            d, score = hit
            recipe = self.corpus[d]
            title = self.norm.tokens(recipe["title"])
            categories = self.norm.tokens(" ".join(recipe.get("categories", [])))
            kind = len(dishes.intersection(title + categories))
            bonus = 0.35 * kind
            # При частичном совпадении бонус за молоко не должен вытеснить ягоды.
            if frequent and counts[d] == len(positive):
                ingredients = [self.ingredient(i["name"]) for i in recipe["ingredients"]]
                # Упоминание сыра только в общей категории салатов недостаточно.
                supported = sum(t in title or any(t in words for words in ingredients) for t in frequent)
                bonus += 0.25 * supported
                if frequent == positive:
                    bonus += 0.15 * supported / max(1, len(ingredients))
            return base_key((d, score * (1 + bonus)))

        hits[:WINDOW] = sorted(hits[:WINDOW], key=key)
        return hits if k is None else hits[:max(0, k)]
