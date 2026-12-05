import { create } from "zustand";
import { persist } from "zustand/middleware";
import { changeLocale } from "../i18n";

export type Theme = "light" | "dark";

function systemTheme(): Theme {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

interface PreferencesState {
  theme: Theme;
  setTheme: (t: Theme) => void;
  uiLocale: string | null;
  setUiLocale: (locale: string | null) => void;
}

export const usePreferencesStore = create<PreferencesState>()(
  persist(
    (set) => ({
      theme: systemTheme(),
      setTheme: (t) => set({ theme: t }),
      uiLocale: null,
      setUiLocale: (locale) => {
        set({ uiLocale: locale });
        // Goes through changeLocale rather than i18n.changeLanguage: the
        // target locale's chunk may not be loaded yet, and switching before
        // it is would leave the UI in English under the new language code.
        // Resolving null back to the browser's preference is changeLocale's
        // job too, so this no longer parses navigator.language itself.
        void changeLocale(locale);
      },
    }),
    { name: "shoebill-feed-prefs" }
  )
);
