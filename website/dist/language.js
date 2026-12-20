(() => {
  "use strict";

  const STORAGE_KEY = "curvemole-language";
  const SUPPORTED = ["en", "it", "fr", "es", "zh_Hans"];

  function normalizeLanguage(value) {
    if (!value) return null;
    const tag = String(value).trim().toLowerCase().replaceAll("_", "-");
    if (tag === "en" || tag.startsWith("en-")) return "en";
    if (tag === "it" || tag.startsWith("it-")) return "it";
    if (tag === "fr" || tag.startsWith("fr-")) return "fr";
    if (tag === "es" || tag.startsWith("es-")) return "es";
    if (tag === "zh" || tag.startsWith("zh-")) return "zh_Hans";
    return null;
  }

  function detectLanguage(languages) {
    for (const language of languages || []) {
      const normalized = normalizeLanguage(language);
      if (normalized) return normalized;
    }
    return "en";
  }

  function pageParts(pathname) {
    const parts = pathname.split("/").filter(Boolean);
    const last = parts.at(-1) || "";
    const page = last.endsWith(".html") ? last : "index.html";
    const directories = last.endsWith(".html") ? parts.slice(0, -1) : parts;
    const current = SUPPORTED.includes(directories.at(-1)) && directories.at(-1) !== "en"
      ? directories.at(-1)
      : "en";
    const base = current === "en" ? directories : directories.slice(0, -1);
    return { base, current, page };
  }

  function targetPath(pathname, language) {
    const { base, page } = pageParts(pathname);
    const prefix = base.length ? `/${base.join("/")}/` : "/";
    return language === "en" ? `${prefix}${page}` : `${prefix}${language}/${page}`;
  }

  function chooseLanguage({ stored, languages, current }) {
    const manual = normalizeLanguage(stored);
    if (manual) return manual;
    // An explicit localized URL wins over browser detection.  Automatic
    // detection is therefore applied only from the English root pages.
    if (current !== "en") return current;
    return detectLanguage(languages);
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { chooseLanguage, detectLanguage, normalizeLanguage, pageParts, targetPath };
    return;
  }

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

  const { current } = pageParts(window.location.pathname);
  const chosen = chooseLanguage({
    stored,
    languages: navigator.languages?.length ? navigator.languages : [navigator.language],
    current,
  });
  if (chosen !== current) {
    const target = targetPath(window.location.pathname, chosen)
      + window.location.search + window.location.hash;
    window.location.replace(target);
  }
})();
