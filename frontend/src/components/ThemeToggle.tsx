import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

const THEME_KEY = "ai-chef.theme";

export function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === "dark");
  useEffect(() => {
    function sync(event: StorageEvent) {
      if (event.key !== THEME_KEY && event.key !== null) return;
      const next = event.newValue === "dark";
      document.documentElement.dataset.theme = next ? "dark" : "light";
      setDark(next);
    }
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  function toggle() {
    const theme = dark ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    setDark(!dark);
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      // The current page can still switch themes when browser storage is blocked.
    }
  }

  return (
    <button className="icon-button theme-toggle" type="button" aria-label="Тёмная тема"
      aria-pressed={dark} title={dark ? "Включить светлую тему" : "Включить тёмную тему"} onClick={toggle}>
      {dark ? <Sun size={20} /> : <Moon size={20} />}
    </button>
  );
}
