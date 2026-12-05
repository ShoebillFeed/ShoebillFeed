import { afterEach, describe, expect, it } from "vitest";
import { formatDistanceToNow, formatDistanceToNowStrict, subHours } from "date-fns";
import {
  DATE_LOCALE_CODES,
  activeDateLocale,
  formatShortDate,
  loadDateLocale,
} from "./dateLocale";
import { SUPPORTED_LOCALES, FALLBACK_LOCALE } from "./index";

/** date-fns' default locale is process-wide mutable state, so every test has
 *  to hand it back or it leaks into the next one (and into index.test.ts). */
afterEach(async () => {
  await loadDateLocale("en");
});

describe("coverage", () => {
  it("has a date-fns locale for every language the UI offers", () => {
    // The gap this file exists to close: a language with translations but no
    // date-fns locale renders its text correctly and its timestamps in
    // English, which is exactly the half-translated state that was the bug.
    const missing = SUPPORTED_LOCALES.filter(
      (code) => code !== FALLBACK_LOCALE && !DATE_LOCALE_CODES.includes(code),
    );
    expect(missing).toEqual([]);
  });

  it("offers no date locale the UI cannot select", () => {
    const extra = DATE_LOCALE_CODES.filter((code) => !SUPPORTED_LOCALES.includes(code));
    expect(extra).toEqual([]);
  });

  it("excludes the fallback, which needs no chunk", () => {
    // date-fns already defaults to en-US; an entry here would be a download
    // for no change in output.
    expect(DATE_LOCALE_CODES).not.toContain("en");
  });

  it("can actually load every one of them", async () => {
    // Guards the hand-written code -> date-fns name mapping (zh -> zh-CN) and
    // the named export per module (zhCN, not default): a typo in either is a
    // swallowed rejection at runtime, not a build error.
    for (const code of DATE_LOCALE_CODES) {
      await loadDateLocale(code);
      expect(activeDateLocale()).toBe(code);
    }
  });
});

describe("loadDateLocale", () => {
  it("makes relative times come out in the loaded language", async () => {
    const threeHoursAgo = subHours(new Date(), 3);
    expect(formatDistanceToNow(threeHoursAgo, { addSuffix: true })).toContain("hours");

    await loadDateLocale("de");
    const german = formatDistanceToNow(threeHoursAgo, { addSuffix: true });
    expect(german).toContain("Stunden");
    expect(german).not.toContain("hours");
  });

  it("applies to the strict variant the backlog row uses", async () => {
    await loadDateLocale("de");
    expect(formatDistanceToNowStrict(subHours(new Date(), 3), { addSuffix: true })).toContain(
      "Stunden",
    );
  });

  it("switches back to English by clearing the override", async () => {
    await loadDateLocale("de");
    await loadDateLocale("en");
    expect(activeDateLocale()).toBe("en");
    expect(formatDistanceToNow(subHours(new Date(), 3), { addSuffix: true })).toContain("hours");
  });

  it("leaves the active locale alone for a language it doesn't know", async () => {
    await loadDateLocale("xx");
    // Falls through to date-fns' built-in default rather than throwing.
    expect(formatDistanceToNow(subHours(new Date(), 3), { addSuffix: true })).toContain("hours");
  });

  it("keeps the last request when two switches resolve out of order", async () => {
    // Out-of-order resolution is the one race here, since the locale is
    // global: "de" must not land on top of a later "fr".
    const slow = loadDateLocale("de");
    const fast = loadDateLocale("fr");
    await Promise.all([slow, fast]);
    expect(activeDateLocale()).toBe("fr");
    expect(formatDistanceToNow(subHours(new Date(), 3), { addSuffix: true })).toContain("heures");
  });
});

describe("formatShortDate", () => {
  const date = new Date(2026, 11, 5);

  it("reorders month and day per language, which a pattern cannot", async () => {
    // The whole reason these four styles don't go through date-fns' format():
    // "MMM d" is a fixed field order, so a German locale would render
    // "Dez. 5". date-fns has no localized month-and-day skeleton to use
    // instead -- P/PP are full dates only.
    await loadDateLocale("en");
    const english = formatShortDate(date, "monthDay");
    await loadDateLocale("de");
    const german = formatShortDate(date, "monthDay");

    expect(english.indexOf("5")).toBeGreaterThan(0);
    expect(german.indexOf("5")).toBe(0);
    expect(german).not.toBe(english);
  });

  it("localizes the month name itself", async () => {
    await loadDateLocale("de");
    expect(formatShortDate(date, "monthDay")).toContain("Dez");
    await loadDateLocale("fr");
    expect(formatShortDate(date, "monthDay")).toContain("déc");
  });

  it("includes a weekday for the dense tick style", async () => {
    await loadDateLocale("de");
    const tick = formatShortDate(date, "weekdayDay");
    // 5 December 2026 is a Saturday.
    expect(tick).toContain("Sa");
    expect(tick).toContain("5");
  });

  it("adds a two-digit year for wide ranges and omits it otherwise", () => {
    expect(formatShortDate(date, "monthDayShortYear")).toContain("26");
    expect(formatShortDate(date, "monthDayShortYear")).not.toContain("2026");
    expect(formatShortDate(date, "monthDay")).not.toContain("26");
  });

  it("spells the year out in full for a date read on its own", () => {
    expect(formatShortDate(date, "fullDate")).toContain("2026");
  });

  it("rebuilds its cached formatter after a language switch", async () => {
    // The formatter cache is keyed on language as well as style; keyed on
    // style alone it would keep serving the previous language's dates.
    await loadDateLocale("en");
    const before = formatShortDate(date, "fullDate");
    await loadDateLocale("ja");
    expect(formatShortDate(date, "fullDate")).not.toBe(before);
  });
});
