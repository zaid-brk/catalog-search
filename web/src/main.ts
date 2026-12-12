/// <reference types="vite/client" />
import "@fontsource-variable/instrument-sans";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/600.css";
import "./style.css";

interface Info { products: number; dimensions: number; clusters: number; brands: string[]; semantic: boolean; provenance: string; keyword_available: boolean; }
interface Hit { id: string; title: string; description: string; brand: string; color: string; score: number; }
interface Result { hits: Hit[]; mode: "keyword" | "semantic" | "hybrid"; strategy: "exact" | "ivf" | null; eligible: number; comparisons: number; clusters_searched: number; retrieval_ms: number; embedding_ms: number; keyword_ms: number; fusion_ms: number; total_ms: number; semantic: boolean; }
const root = document.querySelector<HTMLElement>("#app")!;
const radio = (name: string, value: string, label: string, checked = false) =>
  `<label class="seg"><input type="radio" name="${name}" value="${value}"${checked ? " checked" : ""}><span>${label}</span></label>`;
root.innerHTML = `
  <header class="masthead"><div class="wrap topbar">
    <h1><a class="logo" href="/" aria-label="Catalog Search"><b>Catalog</b>Search<span class="cursor" aria-hidden="true"></span></a></h1>
    <nav class="toplinks"><button id="theme" type="button" class="link">Light / Dark</button><a class="link" href="https://github.com/zaid-brk/catalog-search">Source</a></nav>
  </div></header>
  <form id="search-form" class="wrap" novalidate>
    <div class="search-line">
      <label for="query" class="sr-only">Search products</label>
      <input id="query" name="query" type="search" maxlength="512" required autocomplete="off" placeholder="Search products">
      <button id="submit" type="submit" class="link" disabled>Search</button>
    </div>
    <div class="controls">
      <fieldset id="mode-group" class="group" disabled><legend>Mode</legend>${radio("mode", "keyword", "Keyword")}${radio("mode", "semantic", "Semantic", true)}${radio("mode", "hybrid", "Hybrid")}</fieldset>
      <div class="group"><label for="brand" class="legend">Brand</label><input id="brand" type="search" list="brand-options" placeholder="Any brand" maxlength="512" autocomplete="off" disabled><datalist id="brand-options"></datalist></div>
      <fieldset id="vector-settings" class="group"><legend>Method</legend>${radio("strategy", "auto", "Auto", true)}${radio("strategy", "exact", "Exact")}${radio("strategy", "ivf", "IVF")}</fieldset>
      <div id="probes-group" class="group"><label for="probes" class="legend">Clusters</label><span class="stepper"><button type="button" class="step" data-step="-1" aria-label="Fewer clusters">-</button><input id="probes" type="number" min="1" value="8" max="4096" inputmode="numeric"><button type="button" class="step" data-step="1" aria-label="More clusters">+</button></span></div>
    </div>
    <div id="error" class="error" role="alert" hidden><b class="error-label">Error</b><span id="error-text"></span></div>
  </form>
  <section class="terminal" aria-label="Search telemetry">
    <div class="wrap term-grid">
      <div class="term-status">
        <p id="status" class="status" data-state="loading">Loading</p>
        <p class="total"><span id="total">-</span><span class="unit"> ms</span></p>
        <p class="term-label">Server total</p>
      </div>
      <div id="idle" class="term-idle">
        <dl class="figures"><div><dt>Products</dt><dd id="i-products">-</dd></div><div><dt>Clusters</dt><dd id="i-clusters">-</dd></div><div><dt>Dimensions</dt><dd id="i-dims">-</dd></div><div class="wide"><dt>Source</dt><dd id="i-source">-</dd></div></dl>
        <p id="mode-note" class="term-label" hidden>Sample catalog: word-hashed vectors</p>
      </div>
      <div id="timing" class="term-timing" hidden><p class="term-label">Timing</p><div id="bar" class="bar"></div><ul id="legend" class="legend-list"></ul></div>
      <div id="figs" class="term-figs" hidden>
        <dl class="figures"><div><dt>Mode</dt><dd id="method">-</dd></div><div><dt>Eligible</dt><dd id="eligible">-</dd></div><div><dt>Compared</dt><dd id="comparisons">-</dd></div><div><dt>Groups</dt><dd id="groups">-</dd></div></dl>
        <div id="map" class="map" aria-hidden="true"></div><p id="map-label" class="term-label"></p>
      </div>
    </div>
    <div class="wrap ticker-line"><span class="term-label">Recent</span><ol id="ticker" class="ticker"></ol></div>
  </section>
  <section id="search-results" class="wrap results" aria-labelledby="results-title" hidden>
    <div class="results-head"><h2 id="results-title">Results</h2><span id="result-count"></span></div>
    <div id="results" aria-live="polite"></div>
  </section>`;

function element<T extends HTMLElement>(id: string): T { return document.getElementById(id) as T; }
const form = element<HTMLFormElement>("search-form");
const query = element<HTMLInputElement>("query");
const submit = element<HTMLButtonElement>("submit");
const error = element<HTMLDivElement>("error");
const results = element<HTMLDivElement>("results");
const brand = element<HTMLInputElement>("brand");
const modeGroup = element<HTMLFieldSetElement>("mode-group");
const vectorSettings = element<HTMLFieldSetElement>("vector-settings");
const probes = element<HTMLInputElement>("probes");
const status = element("status");
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const radioValue = (name: string) => (form.elements.namedItem(name) as RadioNodeList).value;

// Theme: starts from the OS setting, a click pins the choice in localStorage.
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
const currentTheme = () => document.documentElement.dataset.theme ?? (darkQuery.matches ? "dark" : "light");
const themeButton = element<HTMLButtonElement>("theme");
function paintTheme() {
  const theme = currentTheme();
  themeButton.innerHTML = `<span${theme === "light" ? ' class="on"' : ""}>Light</span> / <span${theme === "dark" ? ' class="on"' : ""}>Dark</span>`;
  themeButton.setAttribute("aria-label", `Switch to ${theme === "light" ? "dark" : "light"} theme`);
}
themeButton.addEventListener("click", () => {
  const next = currentTheme() === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch { /* private mode */ }
  paintTheme();
});
darkQuery.addEventListener("change", paintTheme);
paintTheme();

modeGroup.addEventListener("change", () => {
  const keywordOnly = radioValue("mode") === "keyword";
  vectorSettings.hidden = keywordOnly;
  element("probes-group").hidden = keywordOnly;
  vectorSettings.disabled = keywordOnly;
  probes.disabled = keywordOnly;
});
document.querySelectorAll<HTMLButtonElement>(".step").forEach(button =>
  button.addEventListener("click", () => { if (button.dataset.step === "1") probes.stepUp(); else probes.stepDown(); }));
const brands = new Set<string>();
const selectedBrand = () => brand.value.trim().replace(/[A-Z]/g, character => character.toLowerCase());
brand.addEventListener("input", () => {
  const value = selectedBrand();
  brand.setCustomValidity(value && !brands.has(value) ? "Select a brand from the list or clear the field." : "");
});
const number = (value: number) => value.toLocaleString();
const milliseconds = (value: number) => `${value.toFixed(value < 1 ? 3 : 1)} ms`;
const modeLabels = { keyword: "Keyword", semantic: "Semantic", hybrid: "Hybrid" };
const scoreLabels = { keyword: "BM25 score", semantic: "Cosine similarity", hybrid: "Rank fusion score" };
let clusters = 0;
// Empty when the gateway serves this page. Set at build time when the page is a
// separate static site, so it loads instantly while the API is asleep.
const API = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

function setStatus(state: "loading" | "waking" | "ready" | "searching" | "done" | "err", detail = "") {
  status.dataset.state = state;
  status.textContent = { loading: "Loading", waking: "Waking", ready: "Ready", searching: "Searching", done: "Done", err: "Err" }[state] + detail;
}
function showError(message: string) { element("error-text").textContent = message; error.hidden = false; setStatus("err"); }
async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(API + url, options);
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try { const body = await response.json(); if (typeof body.detail === "string") message = body.detail; } catch { /* retain status */ }
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

function countUp(target: HTMLElement, value: number) {
  if (reduceMotion.matches) { target.textContent = value.toFixed(2); return; }
  const start = performance.now();
  const tick = (now: number) => {
    const t = Math.min(1, (now - start) / 400);
    target.textContent = (value * (1 - (1 - t) ** 3)).toFixed(2);
    if (t < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

function renderTerminal(result: Result) {
  const keywordOnly = result.mode === "keyword";
  const vector = result.mode !== "keyword";
  const parts: [string, number][] = [];
  if (vector) parts.push(["Encode", result.embedding_ms], ["C++ retrieval", result.retrieval_ms]);
  if (result.mode !== "semantic") parts.push(["Keyword", result.keyword_ms]);
  if (result.mode === "hybrid") parts.push(["Fusion", result.fusion_ms]);
  parts.push(["Other", Math.max(0, result.total_ms - parts.reduce((sum, [, ms]) => sum + ms, 0))]);
  const total = parts.reduce((sum, [, ms]) => sum + ms, 0) || 1;
  const bar = element("bar"); const legend = element("legend");
  bar.replaceChildren(); legend.replaceChildren();
  bar.style.animation = "none"; void bar.offsetWidth; bar.style.animation = "";
  parts.forEach(([label, ms], i) => {
    const segment = document.createElement("span");
    segment.className = `seg-bar s${i === parts.length - 1 ? "o" : i}`;
    segment.style.width = `${(ms / total) * 100}%`;
    const item = document.createElement("li");
    const swatch = document.createElement("i"); swatch.className = segment.className;
    const name = document.createElement("span"); name.textContent = label;
    const value = document.createElement("b"); value.textContent = milliseconds(ms);
    item.append(swatch, name, value);
    bar.append(segment); legend.append(item);
  });

  element("method").textContent = keywordOnly ? modeLabels[result.mode] : `${modeLabels[result.mode]} (${result.strategy === "exact" ? "Exact" : "IVF"})`;
  element("eligible").textContent = number(result.eligible);
  element("comparisons").textContent = keywordOnly ? "-" : number(result.comparisons);
  element("groups").textContent = keywordOnly ? "-" : number(result.clusters_searched);
  // ponytail: API reports only how many clusters were probed, so the first N cells light up, not the actual ones.
  const map = element("map"); map.classList.toggle("dim", keywordOnly);
  const lit = keywordOnly ? 0 : result.clusters_searched;
  Array.from(map.children).forEach((cell, i) => cell.classList.toggle("lit", i < lit));
  element("map-label").textContent = `${keywordOnly ? "-" : number(result.clusters_searched)} / ${number(clusters)} groups`;
  element("idle").hidden = true; element("timing").hidden = false; element("figs").hidden = false;
  countUp(element("total"), result.total_ms);

  const ticker = element("ticker");
  const entry = document.createElement("li");
  const text = query.value.trim();
  entry.textContent = `${text.length > 24 ? `${text.slice(0, 23)}…` : text} ${modeLabels[result.mode]} ${result.total_ms.toFixed(2)} ms`;
  ticker.prepend(entry);
  while (ticker.children.length > 8) ticker.lastElementChild!.remove();
}

function render(result: Result) {
  element("search-results").hidden = false;
  results.replaceChildren();
  element("result-count").textContent = `${result.hits.length} results`;
  if (!result.hits.length) {
    const empty = document.createElement("div"); empty.className = "empty";
    const heading = document.createElement("h3"); heading.textContent = "No results";
    const text = document.createElement("p");
    text.textContent = !result.eligible ? "Try clearing the brand filter."
      : result.mode === "keyword" ? "Try different keywords or switch search mode."
      : "Try exact search or search more groups.";
    empty.append(heading, text); results.append(empty);
  }
  for (const [i, hit] of result.hits.entries()) {
    const row = document.createElement("article"); row.className = "product"; row.style.setProperty("--i", String(i));
    const rank = document.createElement("span"); rank.className = "rank"; rank.textContent = String(i + 1).padStart(2, "0");
    const content = document.createElement("div");
    const meta = document.createElement("p"); meta.className = "product-meta";
    const brandName = document.createElement("b"); brandName.textContent = hit.brand;
    meta.append(brandName);
    if (hit.color) { const color = document.createElement("span"); color.textContent = hit.color; meta.append(" ", color); }
    const title = document.createElement("h3"); title.textContent = hit.title;
    const description = document.createElement("p"); description.className = "description"; description.textContent = hit.description;
    const scoreLabel = scoreLabels[result.mode];
    const score = document.createElement("span"); score.className = "score";
    score.textContent = hit.score.toFixed(result.mode === "hybrid" ? 4 : 3);
    score.title = scoreLabel;
    score.setAttribute("aria-label", `${scoreLabel} ${score.textContent}`);
    content.append(meta, title, description); row.append(rank, content, score); results.append(row);
  }
  renderTerminal(result);
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (!form.reportValidity() || !query.value.trim()) return;
  error.hidden = true; submit.disabled = true; submit.textContent = "Searching"; results.setAttribute("aria-busy", "true"); setStatus("searching");
  try {
    const result = await fetchJson<Result>("/api/search", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: query.value.trim(), brand: selectedBrand(), mode: radioValue("mode"), strategy: radioValue("strategy"), probes: probes.disabled ? 8 : Number(probes.value), k: 10 }) });
    render(result);
    setStatus("done");
  } catch (cause) { showError(cause instanceof Error ? cause.message : "Search failed"); }
  finally { submit.disabled = false; submit.textContent = "Search"; results.removeAttribute("aria-busy"); }
});

// A free Render service sleeps when idle and takes about a minute to wake.
// Keep retrying /api/info for up to 3 minutes and show the wait instead of an error.
async function loadInfo(): Promise<Info> {
  const started = performance.now();
  for (;;) {
    try { return await fetchJson<Info>("/api/info"); }
    catch (cause) {
      const seconds = Math.round((performance.now() - started) / 1000);
      if (seconds >= 180) throw cause;
      setStatus("waking", ` ${seconds}s`);
      await new Promise(resolve => setTimeout(resolve, 3000));
    }
  }
}

async function initialize() {
  try {
    const info = await loadInfo();
    clusters = info.clusters;
    query.placeholder = `Search ${number(info.products)} products`;
    const options = document.createDocumentFragment();
    for (const value of info.brands) {
      brands.add(value);
      const option = document.createElement("option"); option.value = value; options.append(option);
    }
    element<HTMLDataListElement>("brand-options").replaceChildren(options);
    brand.disabled = false;
    modeGroup.disabled = !info.keyword_available;
    probes.max = String(Math.max(1, info.clusters));
    probes.value = String(Math.min(8, Math.max(1, info.clusters)));
    element("i-products").textContent = number(info.products);
    element("i-clusters").textContent = number(info.clusters);
    element("i-dims").textContent = number(info.dimensions);
    element("i-source").textContent = info.provenance;
    element("mode-note").hidden = info.semantic;
    element("map").replaceChildren(...Array.from({ length: info.clusters }, () => document.createElement("i")));
    setStatus("ready");
    submit.disabled = false;
  } catch (cause) { element("i-products").textContent = "Disconnected"; showError(cause instanceof Error ? cause.message : "Could not connect to the API"); }
}
void initialize();
