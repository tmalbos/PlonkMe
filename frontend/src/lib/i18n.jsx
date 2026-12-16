import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setErrorTranslator } from "./api.js";

// One catalog per language and namespace. A namespace is fetched the first time a page needs it.
const cache = new Map(); // `${lang}/${namespace}` -> messages
const inflight = new Map(); // `${lang}/${namespace}` -> request
export const NAMESPACES = ["common", "explore", "country", "analysis", "history", "study", "replay", "technical", "settings", "anki"];

function loadNamespace(lang, namespace) {
  const key = `${lang}/${namespace}`;
  if (cache.has(key)) return Promise.resolve(cache.get(key));
  if (!inflight.has(key)) {
    const request = api(`/i18n/${namespace}`)
      .then((body) => {
        const messages = body.messages || {};
        cache.set(key, messages);
        return messages;
      })
      .finally(() => inflight.delete(key));
    inflight.set(key, request);
  }
  return inflight.get(key);
}

const interpolate = (text, values) => (values
  ? text.replace(/\{(\w+)\}/g, (match, name) => (values[name] ?? match))
  : text);

export function tr(lang, key, values) {
  const [namespace, ...rest] = key.split(".");
  const catalog = cache.get(`${lang}/${namespace}`);
  if (!catalog) return "";
  return interpolate(catalog[rest.join(".")] ?? key, values);
}

/** Fetch a namespace before first render (the app shell's copy, for example). */
export const preloadNamespace = (lang, namespace) => loadNamespace(lang, namespace);
export const preloadAll = (lang) => Promise.all(NAMESPACES.map((namespace) => loadNamespace(lang, namespace)));

const Ctx = createContext(null);

/** Language state plus lazy, cached namespace loading. `t` reads what is loaded already. */
export function I18nProvider({ lang: initial, children }) {
  const [lang, setLang] = useState(initial || "en");
  const [version, setVersion] = useState(0);
  const bump = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => { preloadAll(lang).then(bump, bump); }, [lang, bump]);

  const ensure = useCallback(
    (namespace) => loadNamespace(lang, namespace).then(bump, bump),
    [lang, bump],
  );

  const t = useCallback((key, values) => tr(lang, key, values), [lang]);

  useEffect(() => { setErrorTranslator(t); }, [t]);
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);

  // `version` changes whenever a namespace arrives, so consumers re-render with the new copy.
  const value = useMemo(() => ({ lang, setLang, t, ensure, rev: version }), [lang, t, ensure, version]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useI18n = () => useContext(Ctx);

/** Load a page's namespace on mount so its t() calls resolve. */
export function useNamespace(namespace) {
  const { ensure } = useI18n();
  useEffect(() => { ensure(namespace); }, [ensure, namespace]);
}
