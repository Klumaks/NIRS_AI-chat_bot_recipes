import { expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RagRecipeForm } from "../pages/RagRecipeForm";

it("показывает ошибку повтора, сохраняет ввод и отправляет очищенный рецепт", async () => {
  const save = vi.fn();
  const user = userEvent.setup();
  render(<RagRecipeForm initial={null} onSave={save} onCancel={vi.fn()} disabled={false} saving={false} error={null} />);
  await user.type(screen.getByLabelText("Название"), "Омлет");
  await user.type(screen.getByLabelText(/Источник/), "https://example.org/egg");
  await user.type(screen.getByLabelText("Продукт 1"), "Яйцо куриное");
  const second = screen.getByLabelText("Продукт 2");
  await user.type(second, "Яйцо");
  const submit = screen.getByRole("button", { name: "Добавить рецепт" });
  await user.click(submit);
  expect(save).not.toHaveBeenCalled();
  expect(screen.getByRole("alert")).toHaveTextContent("повторяющиеся ингредиенты");
  await user.clear(second);
  await user.type(second, "Молоко");
  await user.click(screen.getByText("Дополнительные данные"));
  const calories = screen.getByLabelText("Калории, ккал");
  await user.type(calories, "901");
  expect(calories).toBeInvalid();
  await user.click(submit);
  expect(save).not.toHaveBeenCalled();
  await user.clear(calories);
  await user.click(submit);
  expect(save).toHaveBeenCalledWith(expect.objectContaining({
    title: "Омлет", total_time_minutes: null, nutrition_per_100g: expect.objectContaining({ kcal: null }),
    ingredients: [{ name: "Яйцо", amount: null }, { name: "Молоко", amount: null }],
  }));
  cleanup();
});
