import { useEffect, useMemo, useRef, useState } from "react";
import ErrorBox from "../../components/ErrorBox.jsx";
import Flag from "../../components/Flag.jsx";
import { useI18n } from "../../lib/i18n.jsx";
import RichText from "../Explore/country/richText.jsx";
import { download, toGeoJSON } from "./export.js";
import FileDropPanel from "./FileDropPanel.jsx";
import PolyMap from "./PolyMap.jsx";
import "./technical.css";

export default function HedgeMap() {
  const { t } = useI18n();
  const uploading = useRef(false);
  const [snapshot, setSnapshot] = useState(null);
  const [countries, setCountries] = useState([]);
  const [country, setCountry] = useState("");
  const [point, setPoint] = useState(null);
  const [loading, setLoading] = useState(false);
  const [fileName, setFileName] = useState("");
  const [error, setError] = useState("");
  const [selected, setSelected] = useState([]);
  const [combined, setCombined] = useState(null);
  const [search, setSearch] = useState("");

  const [divisions, setDivisions] = useState([]);
  const [pickedDivisions, setPickedDivisions] = useState({}); // country code -> names
  const [divisionSearch, setDivisionSearch] = useState("");

  const [clues, setClues] = useState([]);
  const [picked, setPicked] = useState({}); // clue key -> depth
  const [opened, setOpened] = useState({});
  const [clueResult, setClueResult] = useState(null);

  const [target, setTarget] = useState("4000");
  const [areas, setAreas] = useState(null);
  const run = useRef(null);

  useEffect(() => () => run.current?.abort(), []);

  const [missing, setMissing] = useState(false);
  useEffect(() => {
    fetch("/api/technical/hedges/coverage")
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error(response.statusText))))
      .then((body) => {
        if (body.snapshot === null) return setMissing(true);
        setSnapshot((current) => current ?? { snapshot: body.snapshot });
        setFileName((current) => current || body.snapshot);
      })
      .catch((e) => setError(e.message));
  }, []);

  const closeAreas = () => {
    run.current?.abort();
    setAreas(null);
  };

  const post = async (path, payload, signal) => {
    const response = await fetch(`/api/technical/hedges/${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : response.statusText);
    return body;
  };

  const divide = async () => {
    run.current?.abort();
    setPicked({});
    const controller = new AbortController();
    run.current = controller;
    setError("");
    setAreas({ features: [], done: false, controller });
    try {
      const body = await post("areas", { code: country, target: Number(target) }, controller.signal);
      const features = body.features.map((f) => ({
        ...f,
        properties: {
          ...f.properties,
          color: `hsl(${Math.round(f.properties.index * 137.5) % 360}, 65%, 55%)`,
          tag: t("technical.hedges.score", { name: f.properties.name, score: f.properties.mean_score.toLocaleString() }),
        },
      }));
      setAreas({ features, done: true, controller, score: body.mean_score });
    } catch (e) {
      if (!controller.signal.aborted) {
        setError(e.message);
        setAreas(null);
      }
    }
  };

  useEffect(() => {
    fetch("/api/technical/hedges/countries")
      .then(async (response) => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || response.statusText);
        setCountries(body);
      })
      .catch((e) => setError(e.message));
  }, []);

  const divisionsOf = (list) => Object.fromEntries(
    list.filter((c) => pickedDivisions[c]?.length).map((c) => [c, pickedDivisions[c]]));
  const countryDivisionKey = JSON.stringify(divisionsOf([country]));
  const divisionKey = JSON.stringify(divisionsOf([country, ...selected]));

  useEffect(() => {
    setError("");
    if (!snapshot || !country) return undefined;
    const controller = new AbortController();
    post("points", { codes: [country], divisions: JSON.parse(countryDivisionKey) }, controller.signal)
      .then(setPoint)
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [snapshot, country, countryDivisionKey]);

  useEffect(() => {
    setError("");
    if (!selected.length) return setCombined(null);
    const controller = new AbortController();
    post("points", { codes: [country, ...selected], divisions: JSON.parse(divisionKey) }, controller.signal)
      .then(setCombined)
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [snapshot, selected, divisionKey]);

  const shown = useMemo(() => (combined ? [combined] : point ? [point] : null), [point, combined]);

  const pick = (code) => {
    closeAreas();
    setSelected([]);
    setSearch("");
    setPoint(null);
    setCombined(null);
    setPickedDivisions({});
    setDivisionSearch("");
    setCountry(code);
  };

  const toggleDivision = ({ code, name }) => setPickedDivisions((all) => {
    const names = all[code] ?? [];
    return { ...all, [code]: names.includes(name) ? names.filter((n) => n !== name) : [...names, name] };
  });

  const toggle = (code) => setSelected((codes) =>
    codes.includes(code) ? codes.filter((c) => c !== code) : [...codes, code]);

  const codes = country ? [country, ...selected] : [];
  const codesKey = codes.join(",");
  const keyOf = (c) => `${c.code}/${c.id}`;
  const active = clues.filter((c) => codes.includes(c.code) && keyOf(c) in picked);
  const activeKey = JSON.stringify(active.map((c) => ({ code: c.code, id: c.id, depth: picked[keyOf(c)] })));

  useEffect(() => {
    if (!codesKey) return setClues([]);
    const controller = new AbortController();
    fetch(`/api/technical/hedges/clues?${codesKey.split(",").map((c) => `codes=${c}`).join("&")}`,
      { signal: controller.signal })
      .then(async (response) => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || response.statusText);
        setClues(body);
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [codesKey]);

  useEffect(() => {
    if (!codesKey) return setDivisions([]);
    const controller = new AbortController();
    fetch(`/api/technical/hedges/divisions?${codesKey.split(",").map((c) => `codes=${c}`).join("&")}`,
      { signal: controller.signal })
      .then(async (response) => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || response.statusText);
        setDivisions(body);
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [codesKey]);

  const clueKey = `${codesKey}|${activeKey}`;

  useEffect(() => {
    if (!snapshot || !active.length) return setClueResult(null);
    setError("");
    const controller = new AbortController();
    post("clue-points", { codes, clues: JSON.parse(activeKey) }, controller.signal)
      .then((body) => {
        const stains = {};
        const features = body.features.map((f) => {
          const { clue, name, mean_score: score, hedge } = f.properties;
          stains[clue] ??= [];
          if (!stains[clue].includes(name)) stains[clue].push(name);
          const hue = clue === null ? 0 : clues.indexOf(active[clue]) * 137.5 + stains[clue].indexOf(name) * 47;
          const label = clue === null
            ? t("technical.hedges.else")
            : [active[clue].title, name].filter(Boolean).join(" · ");
          return { ...f, properties: {
            ...f.properties,
            label,
            color: clue === null ? "#9aa5b1" : `hsl(${Math.round(hue) % 360}, 65%, 55%)`,
            tag: `${label} · ${t("technical.hedges.clueScore", { score: score.toLocaleString() })}`,
          } };
        });
        setClueResult({ features, key: clueKey });
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [snapshot, clueKey]);

  const toggleClue = (clue) => {
    closeAreas();
    setPicked(({ [keyOf(clue)]: depth, ...rest }) =>
      depth !== undefined ? rest : { ...rest, [keyOf(clue)]: clue.depths[0] ?? null });
  };

  const cluePoints = clueResult?.features.filter((f) => f.geometry.type === "Point");

  const bounds = useMemo(() => {
    if (!shown) return null;
    const [w, s, e, n] = shown[0].properties.bounds;
    const [lon, lat] = shown[0].geometry.coordinates;
    return { w: Math.min(w, lon), s: Math.min(s, lat), e: Math.max(e, lon), n: Math.max(n, lat) };
  }, [shown]);

  const upload = async (file) => {
    if (!file || uploading.current) return;
    uploading.current = true;
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`/api/technical/hedges/upload?filename=${encodeURIComponent(file.name)}`,
        { method: "POST", body: file });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || response.statusText);
      }
      setSnapshot(await response.json()); // a new object each time, so the point is calculated again
      setSelected([]);
      closeAreas();
      setFileName(file.name);
    } catch (e) {
      setError(e.message);
    } finally {
      uploading.current = false;
      setLoading(false);
    }
  };

  const describe = (id) => {
    const { name, mean_score } = shown[id].properties;
    return t("technical.hedges.score", { name, score: mean_score.toLocaleString(undefined, { maximumFractionDigits: 1 }) });
  };

  const features = useMemo(() => ({
    type: "FeatureCollection",
    features: areas?.done ? areas.features : clueResult?.features ?? (shown ?? []).map((f, i) => ({
      ...f, properties: { ...f.properties, color: "#f28e2b", tag: describe(i) },
    })),
  }), [areas, clueResult, shown]);

  return <div className="tp">
    <div className="tp-side">
      {missing && !snapshot && <p role="status">
        {t("technical.hedges.missing")} <a href="#/settings">{t("technical.hedges.openSettings")}</a>
      </p>}
      <FileDropPanel title={t("technical.hedges.fileTitle")} accept=".pmtiles" loading={loading} upload={upload}
        value={fileName} placeholder="C:\maps\street-view-coverage.pmtiles" />
      <h3>{t("technical.shared.country")}</h3>
      <div className="tp-row">
        {country && <Flag code={country} width={28} />}
        <select aria-label={t("technical.shared.country")} value={country} disabled={!snapshot || loading}
          onChange={(e) => pick(e.target.value)}>
          <option value="">{t("technical.hedges.pick")}</option>
          {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
        </select>
      </div>
      {snapshot && country && !error && (!shown || (selected.length > 0 && !combined)) &&
        <p className="muted" role="status">{t("technical.hedges.calculating")}</p>}
      {shown && <>
        <p className="muted" role="status">{describe(0)}</p>
        <h3>{t("technical.hedges.target")}</h3>
        <div className="tp-row tp-target">
          <input type="number" min="1" max="4930" value={target} aria-label={t("technical.hedges.target")}
            onChange={(e) => setTarget(e.target.value)} />
          <button type="button" className="btn ghost" disabled={!(target > 0 && target <= 4930) || loading} onClick={divide}>
            {t("technical.hedges.divide")}
          </button>
        </div>
        {areas && <>
          <p className="muted" role="status">
            {areas.done
              ? t("technical.hedges.areas", { n: (areas.features.length / 2).toLocaleString(), score: areas.score.toLocaleString() })
              : t("technical.hedges.calculating")}
          </p>
          <button type="button" className="link-btn" onClick={closeAreas}>{t("technical.hedges.back")}</button>
        </>}
        <h3>{t("technical.hedges.combine")}</h3>
        <details className="tp-multi">
          <summary>
            <span>{selected.length
              ? countries.filter((c) => selected.includes(c.code)).map((c) => c.name).join(", ")
              : t("technical.hedges.pick")}</span>
          </summary>
          <input type="search" value={search} aria-label={t("technical.hedges.search")}
            placeholder={t("technical.hedges.search")} onChange={(e) => setSearch(e.target.value)} />
          {selected.length > 0 && <button type="button" className="link-btn" onClick={() => setSelected([])}>
            {t("technical.hedges.clear")}
          </button>}
          <div className="tp-tags">
            {countries.filter((p) => p.code !== country && p.name.toLowerCase().includes(search.trim().toLowerCase()))
              .map((p) => <label className="tp-chk" key={p.code}>
                <input type="checkbox" checked={selected.includes(p.code)} onChange={() => toggle(p.code)} />
                <Flag code={p.code} width={20} />{p.name}
              </label>)}
          </div>
        </details>
        {divisions.length > 0 && <>
          <h3>{t("technical.hedges.divisions")}</h3>
          <details className="tp-multi">
            <summary>
              <span>{Object.values(divisionsOf(codes)).flat().join(", ") || t("technical.hedges.pickDivisions")}</span>
            </summary>
            <input type="search" value={divisionSearch} aria-label={t("technical.hedges.searchDivisions")}
              placeholder={t("technical.hedges.searchDivisions")} onChange={(e) => setDivisionSearch(e.target.value)} />
            {Object.keys(divisionsOf(codes)).length > 0 &&
              <button type="button" className="link-btn" onClick={() => setPickedDivisions({})}>
                {t("technical.hedges.clear")}
              </button>}
            <div className="tp-tags">
              {divisions.filter((d) => codes.includes(d.code)
                && d.name.toLowerCase().includes(divisionSearch.trim().toLowerCase()))
                .map((d) => <label className="tp-chk" key={`${d.code}/${d.name}`}>
                  <input type="checkbox" checked={!!pickedDivisions[d.code]?.includes(d.name)}
                    onChange={() => toggleDivision(d)} />
                  {selected.length > 0 && <Flag code={d.code} width={20} />}{d.name}
                </label>)}
            </div>
          </details>
        </>}
        {clues.length > 0 && <>
          <h3>{t("technical.hedges.clues")}</h3>
          <details className="tp-multi">
            <summary>
              <span>{active.length ? active.map((c) => c.title).join(", ") : t("technical.hedges.pickClues")}</span>
            </summary>
            {active.length > 0 && <button type="button" className="link-btn" onClick={() => setPicked({})}>
              {t("technical.hedges.clear")}
            </button>}
            <div className="tp-tags">
              {clues.map((c) => <div className="tp-clue" key={keyOf(c)}>
                <label className="tp-chk">
                  <input type="checkbox" checked={keyOf(c) in picked} onChange={() => toggleClue(c)} />
                  {selected.length > 0 && <Flag code={c.code} width={20} />}{c.title}
                </label>
                {c.depths.length > 1 && keyOf(c) in picked
                  ? <select aria-label={t("technical.hedges.depth")} value={picked[keyOf(c)]}
                    onChange={(e) => setPicked({ ...picked, [keyOf(c)]: Number(e.target.value) })}>
                    {c.depths.map((d) => <option key={d} value={d}>{t("technical.hedges.depth")} {d}</option>)}
                  </select>
                  : <span />}
                <button type="button" className="tp-expand" aria-expanded={!!opened[keyOf(c)]}
                  aria-label={t("technical.hedges.expand")}
                  onClick={() => setOpened({ ...opened, [keyOf(c)]: !opened[keyOf(c)] })}>
                  <span className="chev" aria-hidden="true">▸</span>
                </button>
                {opened[keyOf(c)] && <p><RichText text={c.text} /></p>}
              </div>)}
            </div>
          </details>
          {active.length > 0 && clueResult?.key !== clueKey && !error &&
            <p className="muted" role="status">{t("technical.hedges.calculating")}</p>}
          {cluePoints && <div className="tp-tags">
            {cluePoints.map((f) => <div className="tp-hedge" key={f.properties.hedge}>
              <span className="tp-dot" style={{ background: f.properties.color }} />
              <span>{f.properties.tag}</span>
            </div>)}
          </div>}
        </>}
        <button type="button" className="btn ghost" disabled={loading}
          onClick={() => download(new Blob([toGeoJSON({ type: "FeatureCollection", features: cluePoints ?? shown })], { type: "application/geo+json" }), "hedges.geojson")}>
          {t("technical.export.points")}
        </button>
      </>}
    </div>
    <div className="tp-main">
      {error && <ErrorBox message={error} />}
      <PolyMap features={features} bounds={bounds} fitKey={shown?.[0].properties.code} />
    </div>
  </div>;
}
