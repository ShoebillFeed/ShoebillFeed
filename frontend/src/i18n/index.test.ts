import { afterEach, describe, expect, it } from "vitest";
import i18n, {
  FALLBACK_LOCALE,
  changeLocale,
  detectBrowserLocale,
  isSupportedLocale,
  loadLocale,
} from "./index";

/** jsdom's navigator.languages is a prototype getter, so it needs redefining
 *  rather than assigning. */
function setBrowserLanguages(languages: string[], language = languages[0] ?? "en") {
  Object.defineProperty(navigator, "languages", { value: languages, configurable: true });
  Object.defineProperty(navigator, "language", { value: language, configurable: true });
}

const realLanguages = [...(navigator.languages ?? [])];
const realLanguage = navigator.language;

afterEach(() => {
  setBrowserLanguages(realLanguages, realLanguage);
});

describe("isSupportedLocale", () => {
  it("accepts the eagerly-bundled fallback", () => {
    // en has no entry in LOCALE_LOADERS -- it's imported directly -- so it
    // has to be special-cased or it would read as unsupported.
    expect(isSupportedLocale("en")).toBe(true);
  });

  it("accepts a lazily-loaded locale", () => {
    expect(isSupportedLocale("de")).toBe(true);
    expect(isSupportedLocale("hu")).toBe(true);
  });

  it("rejects a language we don't translate", () => {
    expect(isSupportedLocale("xx")).toBe(false);
    expect(isSupportedLocale("")).toBe(false);
  });

  it("rejects a full region tag, which is not a locale key", () => {
    // Callers are expected to have split the region off already.
    expect(isSupportedLocale("de-DE")).toBe(false);
  });
});

describe("detectBrowserLocale", () => {
  it("strips the region from a language tag", () => {
    setBrowserLanguages(["de-DE"]);
    expect(detectBrowserLocale()).toBe("de");
  });

  it("walks past languages we don't translate", () => {
    // The reason this looks at the whole list instead of navigator.language
    // alone: a Welsh-first user who also reads French gets French, not
    // English.
    setBrowserLanguages(["cy", "fr-FR", "en-US"]);
    expect(detectBrowserLocale()).toBe("fr");
  });

  it("honours the order of the preference list", () => {
    setBrowserLanguages(["ja", "de"]);
    expect(detectBrowserLocale()).toBe("ja");
  });

  it("falls back to en when nothing in the list is translated", () => {
    setBrowserLanguages(["cy", "mt"]);
    expect(detectBrowserLocale()).toBe(FALLBACK_LOCALE);
  });

  it("falls back to navigator.language when the list is empty", () => {
    setBrowserLanguages([], "ko-KR");
    expect(detectBrowserLocale()).toBe("ko");
  });

  it("matches case-insensitively", () => {
    setBrowserLanguages(["PT-BR"]);
    expect(detectBrowserLocale()).toBe("pt");
  });

  it("survives an empty navigator entirely", () => {
    setBrowserLanguages([], "");
    expect(detectBrowserLocale()).toBe(FALLBACK_LOCALE);
  });
});

describe("loadLocale", () => {
  it("registers the locale's bundle", async () => {
    await loadLocale("it");
    expect(i18n.hasResourceBundle("it", "translation")).toBe(true);
    expect(i18n.getResource("it", "translation", "common.loading")).toBeTruthy();
  });

  it("is a no-op for the eagerly-bundled fallback", async () => {
    await loadLocale("en");
    expect(i18n.hasResourceBundle("en", "translation")).toBe(true);
  });

  it("does not throw on a language we don't translate", async () => {
    await expect(loadLocale("xx")).resolves.toBeUndefined();
    expect(i18n.hasResourceBundle("xx", "translation")).toBe(false);
  });

  it("can be called repeatedly", async () => {
    await loadLocale("da");
    await loadLocale("da");
    expect(i18n.hasResourceBundle("da", "translation")).toBe(true);
  });
});

describe("changeLocale", () => {
  it("loads the chunk before switching, so no frame renders the wrong language", async () => {
    await changeLocale("pl");
    expect(i18n.language).toBe("pl");
    // The real assertion: the bundle was already in place by the time the
    // language changed, so t() never fell through to English under a "pl"
    // language code.
    expect(i18n.hasResourceBundle("pl", "translation")).toBe(true);
    expect(i18n.t("common.loading")).not.toBe("Loading…");
  });

  it("resolves null to the browser's preference", async () => {
    setBrowserLanguages(["tr-TR"]);
    await changeLocale(null);
    expect(i18n.language).toBe("tr");
  });

  it("falls back to the browser's preference for an untranslated language", async () => {
    setBrowserLanguages(["nl-NL"]);
    await changeLocale("xx");
    expect(i18n.language).toBe("nl");
  });

  it("can return to the fallback locale", async () => {
    await changeLocale("de");
    await changeLocale("en");
    expect(i18n.language).toBe("en");
    expect(i18n.t("common.loading")).toBe("Loading…");
  });
});

describe("plural forms", () => {
  // These keys were originally written with an "(s)" hedge ("{{count}}
  // feed(s)"), which the codebase's existing _one/_other convention already
  // had a proper answer for -- and in German the hedge-free version was
  // outright wrong, rendering "1 Einträge".
  const CASES: Array<[string, string, string]> = [
    ["sources.opmlImported", "1 Feed importiert", "3 Feeds importiert"],
    ["sourceForm.testFound", "Funktioniert – 1 Eintrag gefunden", "Funktioniert – 3 Einträge gefunden"],
  ];

  it("resolves German singular and plural separately", async () => {
    await changeLocale("de");
    for (const [key, one, many] of CASES) {
      expect(i18n.t(key, { count: 1 })).toBe(one);
      expect(i18n.t(key, { count: 3 })).toBe(many);
    }
  });

  it("resolves English singular and plural separately", async () => {
    await changeLocale("en");
    expect(i18n.t("sources.opmlImported", { count: 1 })).toBe("Imported 1 feed");
    expect(i18n.t("sources.opmlImported", { count: 3 })).toBe("Imported 3 feeds");
  });

  it("leaves no un-suffixed form of a pluralised key behind", async () => {
    // A leftover base key would silently win for some i18next versions and
    // reintroduce the un-pluralised string.
    await changeLocale("en");
    for (const key of ["sources.opmlImported", "sourceForm.testFound", "stats.backlogCleared"]) {
      expect(i18n.exists(key)).toBe(false);
      expect(i18n.exists(`${key}_one`)).toBe(true);
      expect(i18n.exists(`${key}_other`)).toBe(true);
    }
  });

  it("never renders a literal (s) hedge in the pluralised keys", async () => {
    for (const locale of ["en", "de", "fr", "nl", "da"]) {
      await changeLocale(locale);
      for (const key of ["sources.opmlImported", "sourceForm.testFound", "stats.backlogCleared"]) {
        expect(i18n.t(key, { count: 1 })).not.toContain("(s)");
        expect(i18n.t(key, { count: 3 })).not.toContain("(s)");
      }
    }
  });
});
