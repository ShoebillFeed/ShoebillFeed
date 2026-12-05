import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./en";
import { loadDateLocale } from "./dateLocale";

/**
 * `en.ts` is `as const`, so `typeof en` has literal types for every string
 * ("Loading…", not `string`) and no other locale could ever satisfy it. This
 * widens the leaves while keeping the key shape, which is the part worth
 * checking: a locale file missing a key is a build error rather than a
 * string that silently falls back to English at runtime.
 */
type Widen<T> = T extends string
  ? string
  : T extends number
    ? number
    : T extends boolean
      ? boolean
      : { [K in keyof T]: Widen<T[K]> };

export type Translation = Widen<typeof en>;

/**
 * `en` is the only locale bundled eagerly, because it is the `fallbackLng`:
 * it has to be available synchronously or the first paint renders raw keys
 * ("feed.emptyTitle") until a chunk arrives. Every other locale is a dynamic
 * import, which Vite emits as its own chunk and only fetches for the user
 * who actually reads that language.
 *
 * Importing all 21 eagerly is what pushed the main bundle past Workbox's
 * default 2 MiB precache cap (hence the raised
 * `workbox.maximumFileSizeToCacheInBytes` in vite.config.ts), and it made
 * every user download 20 translations they will never display.
 *
 * The loaders are spelled out one literal `import()` per locale rather than
 * built from a template string: Vite needs a static specifier to emit a
 * chunk per locale, and it means an arbitrary string can never be turned
 * into a module path.
 */
const LOCALE_LOADERS: Record<string, () => Promise<{ default: Translation }>> = {
  de: () => import("./de"),
  fr: () => import("./fr"),
  es: () => import("./es"),
  it: () => import("./it"),
  nl: () => import("./nl"),
  pl: () => import("./pl"),
  pt: () => import("./pt"),
  ro: () => import("./ro"),
  ru: () => import("./ru"),
  uk: () => import("./uk"),
  zh: () => import("./zh"),
  ja: () => import("./ja"),
  ko: () => import("./ko"),
  tr: () => import("./tr"),
  sv: () => import("./sv"),
  da: () => import("./da"),
  nb: () => import("./nb"),
  fi: () => import("./fi"),
  cs: () => import("./cs"),
  hu: () => import("./hu"),
};

export const FALLBACK_LOCALE = "en";

/** Every locale the UI can display, `en` first. */
export const SUPPORTED_LOCALES: string[] = [FALLBACK_LOCALE, ...Object.keys(LOCALE_LOADERS)];

/** Every locale the UI can display, `en` included. */
export function isSupportedLocale(code: string): boolean {
  return code === FALLBACK_LOCALE || code in LOCALE_LOADERS;
}

function getStoredLocale(): string | undefined {
  try {
    const raw = localStorage.getItem("shoebill-feed-prefs");
    if (raw) {
      const parsed = JSON.parse(raw);
      return (parsed?.state?.uiLocale as string) ?? undefined;
    }
  } catch {
    // ignore
  }
  return undefined;
}

/**
 * The locale the browser asks for, as a bare language code. Replaces
 * i18next-browser-languagedetector (which was configured for exactly this:
 * `order: ["navigator"], caches: []`) because the choice now has to be made
 * *before* init -- it decides which chunk to fetch, and a plugin that runs
 * during init is too late to be awaited.
 *
 * Walks the full `navigator.languages` preference list rather than only
 * `navigator.language`, so someone whose first choice we don't translate
 * still gets their second instead of falling straight to English.
 */
export function detectBrowserLocale(): string {
  const candidates = navigator.languages?.length ? navigator.languages : [navigator.language];
  for (const tag of candidates) {
    const code = tag?.split("-")[0]?.toLowerCase();
    if (code && isSupportedLocale(code)) return code;
  }
  return FALLBACK_LOCALE;
}

/** The locale to start in: an explicit stored choice, else the browser's. */
export function resolveInitialLocale(): string {
  const stored = getStoredLocale();
  if (stored && isSupportedLocale(stored)) return stored;
  return detectBrowserLocale();
}

i18n.use(initReactI18next).init({
  // Only `en` is registered up front; the rest arrive via addResourceBundle
  // in loadLocale() below.
  resources: { en: { translation: en } },
  // Deliberately started in the fallback rather than the target locale: with
  // no bundle loaded yet, i18next would report the target language while
  // serving English strings, and adding the bundle afterwards fires no
  // `languageChanged`, so nothing would re-render. Starting in `en` means the
  // switch to the real locale is a genuine language change.
  lng: FALLBACK_LOCALE,
  fallbackLng: FALLBACK_LOCALE,
  interpolation: { escapeValue: false },
});

/** Fetches a locale's chunk and registers it. A no-op once loaded. */
export async function loadLocale(code: string): Promise<void> {
  if (code === FALLBACK_LOCALE) return;
  if (i18n.hasResourceBundle(code, "translation")) return;
  const load = LOCALE_LOADERS[code];
  if (!load) return;
  try {
    const mod = await load();
    i18n.addResourceBundle(code, "translation", mod.default, true, true);
  } catch {
    // A failed chunk fetch (offline, a stale service-worker manifest after a
    // deploy) must not take the app down with it -- i18next keeps serving the
    // eagerly-bundled fallback, which is a readable UI in the wrong language
    // rather than a blank screen.
  }
}

/**
 * Loads a locale if needed, then switches to it.
 *
 * Both halves of "a language" are loaded before the switch: the translation
 * bundle and date-fns' locale for that language. In parallel, since neither
 * depends on the other, and both *before* `changeLanguage()` -- that call is
 * what re-renders the tree, and date-fns' locale is plain module state that
 * fires no i18next event, so a late arrival would leave English timestamps
 * under translated text until something else happened to re-render.
 */
export async function changeLocale(code: string | null): Promise<void> {
  const target = code && isSupportedLocale(code) ? code : detectBrowserLocale();
  await Promise.all([loadLocale(target), loadDateLocale(target)]);
  if (i18n.language !== target) await i18n.changeLanguage(target);
}

/**
 * Resolves once the starting locale is displayable. `main.tsx` awaits this
 * before the first render: the alternative is painting English and flipping
 * a frame later, which is worse than the few milliseconds a chunk costs --
 * and the main bundle it was cut from is far larger than the chunk.
 */
export const i18nReady: Promise<void> = changeLocale(resolveInitialLocale());

export default i18n;
