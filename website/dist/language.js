(() => {
  "use strict";

  const STORAGE_KEY = "curvemole-language";
  const DEFAULT_LANGUAGES = [{ code: "en", htmlLang: "en" }];

  function languageConfig(config) {
    const languages = Array.isArray(config) && config.length ? config : DEFAULT_LANGUAGES;
    return languages.map((language) => ({
      code: language.code,
      htmlLang: language.htmlLang || language.code.replaceAll("_", "-"),
    }));
  }

  function parseTag(value) {
    if (!value) return null;
    const parts = String(value).trim().toLowerCase().replaceAll("_", "-").split("-").filter(Boolean);
    if (!parts.length) return null;
    return {
      base: parts[0],
      script: parts.find((part) => part.length === 4) || null,
      tag: parts.join("-"),
    };
  }

  function normalizeLanguage(value, config) {
    const wanted = parseTag(value);
    if (!wanted) return null;
    const languages = languageConfig(config).map((language) => ({
      ...language,
      parsed: parseTag(language.htmlLang),
      codeTag: parseTag(language.code)?.tag,
    }));
    const exact = languages.find(
      (language) => language.parsed.tag === wanted.tag || language.codeTag === wanted.tag,
    );
    if (exact) return exact.code;
    const sameScript = languages.find(
      (language) => language.parsed.base === wanted.base
        && wanted.script && language.parsed.script === wanted.script,
    );
    if (sameScript) return sameScript.code;
    // If only one variant of a language is available, use it for other
    // regional/script variants (for example zh-TW -> zh_Hans when that is
    // the sole Chinese catalog).  Exact/script matches above win when a
    // future registry contains multiple variants.
    const sameBase = languages.filter((language) => language.parsed.base === wanted.base);
    return sameBase.length ? sameBase[0].code : null;
  }

  function detectLanguage(languages, config) {
    for (const language of languages || []) {
      const normalized = normalizeLanguage(language, config);
      if (normalized) return normalized;
    }
    return "en";
  }

  function pageParts(pathname, config) {
    const supported = languageConfig(config).map((language) => language.code);
    const parts = pathname.split("/").filter(Boolean);
    const last = parts.at(-1) || "";
    const page = last.endsWith(".html") ? last : "index.html";
    const directories = last.endsWith(".html") ? parts.slice(0, -1) : parts;
    const current = supported.includes(directories.at(-1)) && directories.at(-1) !== "en"
      ? directories.at(-1)
      : "en";
    const base = current === "en" ? directories : directories.slice(0, -1);
    return { base, current, page };
  }

  function targetPath(pathname, language, config) {
    const { base, page } = pageParts(pathname, config);
    const prefix = base.length ? `/${base.join("/")}/` : "/";
    return language === "en" ? `${prefix}${page}` : `${prefix}${language}/${page}`;
  }

  function chooseLanguage({ stored, languages, current, config }) {
    const manual = normalizeLanguage(stored, config);
    if (manual) return manual;
    // An explicit localized URL wins over browser detection.  Automatic
    // detection is therefore applied only from the English root pages.
    if (current !== "en") return current;
    return detectLanguage(languages, config);
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { chooseLanguage, detectLanguage, normalizeLanguage, pageParts, targetPath };
    return;
  }

  const config = languageConfig(window.CURVEMOLE_LANGUAGES);
  let stored = null;
  try {
    stored = window.localStorage.getItem(STORAGE_KEY);
  } catch (_) {
    stored = null;
  }

  document.querySelectorAll("[data-language-choice]").forEach((link) => {
    link.addEventListener("click", () => {
      try {
        window.localStorage.setItem(STORAGE_KEY, link.dataset.languageChoice);
      } catch (_) {
        // The link itself still performs the manual language change.
      }
    });
  });

  const { current } = pageParts(window.location.pathname, config);
  const chosen = chooseLanguage({
    stored,
    languages: navigator.languages?.length ? navigator.languages : [navigator.language],
    current,
    config,
  });
  if (chosen !== current) {
    const target = targetPath(window.location.pathname, chosen, config)
      + window.location.search + window.location.hash;
    window.location.replace(target);
  }
})();
