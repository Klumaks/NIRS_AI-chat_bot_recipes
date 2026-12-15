import { describe, expect, it } from "vitest";
import { ragRecipeSchema, validateJsonl } from "../lib/rag";

const recipe = {
  title: "Омлет   с сыром", url: "https://example.org/recipe",
  ingredients: [{ name: " Яйцо  куриное ", amount: "2   шт" }, { name: "Сыр" }],
};

describe("Рецепты администратора", () => {
  it("очищает ингредиенты и отличает неизвестные значения от нуля", () => {
    const data = ragRecipeSchema.parse({ ...recipe, total_time_minutes: null,
      nutrition_per_100g: { kcal: null, fat_g: 0 } });
    expect(data.title).toBe("Омлет с сыром");
    expect(data.ingredients[0]).toEqual({ name: "Яйцо", amount: "2 шт" });
    expect(data.nutrition_per_100g).toEqual({ kcal: null, fat_g: 0 });
    expect(data.total_time_minutes).toBeNull();
  });
  it("проверяет границы и повторы после очистки", () => {
    expect(ragRecipeSchema.safeParse({ ...recipe, total_time_minutes: 43200,
      nutrition_per_100g: { kcal: 900, protein_g: 100 } }).success).toBe(true);
    for (const change of [{ total_time_minutes: 43201 }, { total_time_minutes: 1.5 },
      { nutrition_per_100g: { kcal: 901 } }, { nutrition_per_100g: { carbs_g: 100.1 } },
      { ingredients: [...recipe.ingredients, { name: "яйцо" }] }]) {
      expect(ragRecipeSchema.safeParse({ ...recipe, ...change }).success).toBe(false);
    }
  });
  it("показывает строки ошибок и дубликатов JSONL", () => {
    const data = [recipe, { ...recipe, total_time_minutes: 99999 },
      { ...recipe, ingredients: [{ name: "Сыр" }, { name: "Яйцо" }] }];
    const result = validateJsonl(data.map((r) => JSON.stringify(r)).join("\n"), []);
    expect(result.valid).toBe(false);
    expect(result.errors[0].line).toBe(2);
    expect(result.duplicates[0].line).toBe(3);
  });
});
