import { setDefaultOptions } from "date-fns/setDefaultOptions";

/**
 * date-fns' own `Locale` interface lives at `date-fns/locale/types`, which the
 * package's exports map doesn't expose, so it isn't importable under
 * `moduleResolution: "bundler"`. Deriving it from the one locale that is never
 * lazy-loaded gets the identical type through a path that *is* exported.
 */
type DateLocale = (typeof import("date-fns/locale/en-US"))["enUS"];

/**
 * date-fns renders relative times ("3 hours ago") and month/weekday names from
 * whichever locale object it's given, and defaults to en-US when given none.
 * Nothing ever gave it one, so every timestamp in the app -- article age, last
 * fetch, token last-used, processing backlog, chart axes -- stayed English no
 * matter which of the 21 UI languages was selected.
 *
 * Keyed by the same bare language codes `i18n/index.ts` uses, mapped to
 * date-fns' own (sometimes regional) locale names: it has no plain `zh`, only
 * `zh-CN`/`zh-HK`/`zh-TW`, and Simplified is the variant our `zh` translation
 * is written in.
 *
 * Lazily imported for exactly the reason the translations themselves are (see
 * `i18n/index.ts`): bundling all 20 would undo the code-splitting that brought
 * the main chunk back under Workbox's precache cap. One literal `import()` per
 * locale, since Vite needs a static specifier to emit a chunk per locale.
 *
 * `en` is deliberately absent -- it's date-fns' built-in default, so selecting
 * it means clearing the override rather than fetching anything.
 */
const DATE_LOCALE_LOADERS: Record<string, () => Promise<DateLocale>> = {
  de: () => import("date-fns/locale/de").then((m) => m.de),
  fr: () => import("date-fns/locale/fr").then((m) => m.fr),
  es: () => import("date-fns/locale/es").then((m) => m.es),
  it: () => import("date-fns/locale/it").then((m) => m.it),
  nl: () => import("date-fns/locale/nl").then((m) => m.nl),
  pl: () => import("date-fns/locale/pl").then((m) => m.pl),
  pt: () => import("date-fns/locale/pt").then((m) => m.pt),
  ro: () => import("date-fns/locale/ro").then((m) => m.ro),
  ru: () => import("date-fns/locale/ru").then((m) => m.ru),
  uk: () => import("date-fns/locale/uk").then((m) => m.uk),
  zh: () => import("date-fns/locale/zh-CN").then((m) => m.zhCN),
  ja: () => import("date-fns/locale/ja").then((m) => m.ja),
  ko: () => import("date-fns/locale/ko").then((m) => m.ko),
  tr: () => import("date-fns/locale/tr").then((m) => m.tr),
  sv: () => import("date-fns/locale/sv").then((m) => m.sv),
  da: () => import("date-fns/locale/da").then((m) => m.da),
  nb: () => import("date-fns/locale/nb").then((m) => m.nb),
  fi: () => import("date-fns/locale/fi").then((m) => m.fi),
  cs: () => import("date-fns/locale/cs").then((m) => m.cs),
  hu: () => import("date-fns/locale/hu").then((m) => m.hu),
};

/** Language codes with a lazily-loadable date-fns locale (`en` excluded). */
export const DATE_LOCALE_CODES = Object.keys(DATE_LOCALE_LOADERS);

const loadedLocales = new Map<string, DateLocale>();

/**
 * The language whose dates are currently being rendered. Tracked here rather
 * than read back off i18next so this module stays independent of it -- it's
 * `i18n/index.ts` that imports this one, not the other way around.
 */
let activeCode = "en";

/**
 * The most recent `loadDateLocale()` request. Two quick switches (a double
 * click in the language dropdown) can resolve out of order, and the locale is
 * process-wide mutable state, so a slow first chunk could otherwise land after
 * a fast second one and leave the UI in one language with dates in another.
 */
let requestedCode = "en";

/** The language dates are currently rendered in. */
export function activeDateLocale(): string {
  return activeCode;
}

function apply(code: string, locale: DateLocale | undefined): void {
  if (code !== requestedCode) return;
  activeCode = code;
  setDefaultOptions({ locale });
}

/**
 * Points date-fns at `code`'s locale, fetching its chunk on first use. Awaited
 * by `changeLocale()` *before* `i18n.changeLanguage()`, so the re-render that
 * the language switch triggers already has the right dates -- rather than
 * painting German text with English timestamps and correcting it a frame later
 * (which nothing would trigger anyway: this is not i18next state).
 */
export async function loadDateLocale(code: string): Promise<void> {
  requestedCode = code;

  const load = DATE_LOCALE_LOADERS[code];
  if (!load) {
    // `en`, or a code we don't translate at all. date-fns falls back to en-US
    // whenever no default locale is set, so clearing it is the same thing as
    // loading English, minus a request.
    apply(code, undefined);
    return;
  }

  const cached = loadedLocales.get(code);
  if (cached) {
    apply(code, cached);
    return;
  }

  try {
    const locale = await load();
    loadedLocales.set(code, locale);
    apply(code, locale);
  } catch {
    // Same reasoning as a failed translation chunk: keep whatever locale is
    // active. English dates under German text are legible; a thrown error
    // during a language switch is not.
  }
}

/**
 * Absolute-date styles used by the Analyse charts. These go through
 * `Intl.DateTimeFormat` rather than date-fns' `format()` because loading the
 * locale is not enough to make a hand-written pattern correct: `"MMM d"` with
 * the German locale yields "Dez. 5" and with Japanese "12月 5", since the
 * pattern itself fixes the field order. date-fns' localized tokens (`P`, `PP`)
 * only cover full dates, and there is no skeleton for month-and-day or
 * weekday-and-day -- which is what a chart axis needs. Intl orders the fields
 * per locale, is built into the browser, and costs no bundle weight.
 */
const DATE_STYLES = {
  /** Dense axis ticks over a week or less: "Fri 5", "Fr., 5." */
  weekdayDay: { weekday: "short", day: "numeric" },
  /** The common axis tick: "Dec 5", "5. Dez.", "12月5日" */
  monthDay: { month: "short", day: "numeric" },
  /** Ranges wide enough to span a year boundary: "Dec 5, 26" */
  monthDayShortYear: { year: "2-digit", month: "short", day: "numeric" },
  /** A single date read on its own, not as one tick among many. */
  fullDate: { year: "numeric", month: "short", day: "numeric" },
} satisfies Record<string, Intl.DateTimeFormatOptions>;

export type DateStyle = keyof typeof DATE_STYLES;

/**
 * Keyed by language *and* style: an `Intl.DateTimeFormat` is expensive enough
 * to build that a chart re-render shouldn't construct one per tick, and
 * keeping the language in the key means a locale switch can't serve a stale
 * formatter.
 */
const formatterCache = new Map<string, Intl.DateTimeFormat>();

/** Formats an absolute date in the active language. */
export function formatShortDate(date: Date, style: DateStyle): string {
  const key = `${activeCode}|${style}`;
  let formatter = formatterCache.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(activeCode, DATE_STYLES[style]);
    formatterCache.set(key, formatter);
  }
  return formatter.format(date);
}
