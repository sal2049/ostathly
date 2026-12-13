// Self-contained SEP-1865 MCP Apps bridge (JSON-RPC 2.0 over postMessage), zero external scripts.
// Supports Antigravity and Claude Desktop: host theme & CSS variables, auto-resize via ResizeObserver,
// tool-input loading hooks, app-only tools/call, and Antigravity side-pane file preview.
const OST = (() => {
  const pending = new Map();
  let nextId = 1;
  let onResult = () => {};
  let onInput = () => {};
  let hostContext = {};
  let hostCapabilities = {};

  function send(msg) {
    window.parent.postMessage(msg, "*");
  }

  function rpc(method, params) {
    const id = nextId++;
    send({ jsonrpc: "2.0", id, method, params: params || {} });
    return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  }

  function notify(method, params) {
    send({ jsonrpc: "2.0", method, params: params || {} });
  }

  function applyHostContext(ctx) {
    if (!ctx || typeof ctx !== "object") return;
    hostContext = { ...hostContext, ...ctx };
    const root = document.documentElement;
    if (ctx.theme === "dark" || ctx.theme === "light") {
      root.dataset.theme = ctx.theme;
      root.style.colorScheme = ctx.theme;
    }
    const vars = ctx.styles && ctx.styles.variables;
    if (vars && typeof vars === "object") {
      for (const [k, v] of Object.entries(vars)) {
        if (typeof k === "string" && k.startsWith("--") && typeof v === "string") {
          root.style.setProperty(k, v);
        }
      }
    }
  }

  window.addEventListener("message", (event) => {
    const m = event.data;
    if (!m || m.jsonrpc !== "2.0") return;
    if (m.id !== undefined && pending.has(m.id) && !m.method) {
      const p = pending.get(m.id);
      pending.delete(m.id);
      m.error ? p.reject(m.error) : p.resolve(m.result);
      return;
    }
    if (m.method === "ui/notifications/tool-input") {
      onInput(m.params || {});
      return;
    }
    if (m.method === "ui/notifications/tool-result") {
      onResult(m.params || {});
      return;
    }
    if (m.method === "ui/notifications/host-context-changed") {
      applyHostContext(m.params || {});
      resize();
      return;
    }
    if (m.method && m.id !== undefined) {
      send({ jsonrpc: "2.0", id: m.id, result: {} });
    }
  });

  let resizeTimer = null;
  function resize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const rect = document.body.getBoundingClientRect();
      const h = Math.ceil(Math.max(document.documentElement.scrollHeight, rect.height));
      const w = Math.ceil(document.documentElement.scrollWidth);
      notify("ui/notifications/size-changed", { width: w, height: h });
    }, 16);
  }

  async function start(handler, inputHandler) {
    onResult = (r) => {
      handler(r);
      resize();
    };
    if (typeof inputHandler === "function") {
      onInput = (i) => {
        inputHandler(i);
        resize();
      };
    }
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => resize()).observe(document.body);
    }
    try {
      const init = await rpc("ui/initialize", {
        appCapabilities: {},
        appInfo: { name: "ostathly", version: "0.1.0" },
        protocolVersion: "2026-01-26",
      });
      if (init && init.hostCapabilities) hostCapabilities = init.hostCapabilities;
      if (init && init.hostContext) applyHostContext(init.hostContext);
    } catch (_e) {
      /* older hosts: fall back to prefers-color-scheme */
    }
    notify("ui/notifications/initialized", {});
    resize();
  }

  async function callTool(name, args) {
    return rpc("tools/call", { name, arguments: args || {} });
  }

  async function openLink(url) {
    if (!url) return false;
    try {
      await rpc("ui/open-link", { url });
      return true;
    } catch (_e) {
      return false;
    }
  }

  async function openFile(fileUri, fallbackPath) {
    if (fileUri && fileUri.startsWith("file://")) {
      try {
        const res = await rpc("com.google.antigravity/toggle-aux-pane", {
          tabType: "fileView",
          uri: fileUri,
        });
        if (!res || !res.isError) return { ok: true, mode: "pane" };
      } catch (_e) {
        /* Host is not Antigravity (e.g. Claude Desktop): try open-link next */
      }
      const opened = await openLink(fileUri);
      if (opened) return { ok: true, mode: "link" };
    }
    if (fallbackPath && navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(fallbackPath);
        return { ok: true, mode: "copied" };
      } catch (_e) {}
    }
    return { ok: false, mode: "none" };
  }

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") n.className = v;
      else if (k === "disabled" && v === true) n.setAttribute("disabled", "disabled");
      else n.setAttribute(k, String(v));
    }
    for (const k of kids) {
      if (k === undefined || k === null || k === false) continue;
      n.append(k instanceof Node ? k : document.createTextNode(String(k)));
    }
    return n;
  }

  function svg(inner, size = 16, cls = "") {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("width", String(size));
    s.setAttribute("height", String(size));
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("fill", "none");
    s.setAttribute("stroke", "currentColor");
    s.setAttribute("stroke-width", "2");
    s.setAttribute("stroke-linecap", "round");
    s.setAttribute("stroke-linejoin", "round");
    if (cls) s.setAttribute("class", cls);
    s.innerHTML = inner;
    return s;
  }

  function data(result) {
    if (result && result.structuredContent) return result.structuredContent;
    try {
      return JSON.parse(((result && result.content) || [])[0].text);
    } catch (_e) {
      return {};
    }
  }

  function formatBytes(bytes) {
    const b = Number(bytes || 0);
    if (b < 1024) return b + " B";
    if (b < 1024 * 1024) return (b / 1024).toFixed(1).replace(/\.0$/, "") + " KB";
    return (b / (1024 * 1024)).toFixed(2) + " MB";
  }

  function uniBadge(uniId, meta) {
    const id = String(uniId || "").trim().toLowerCase();
    if (!id) return null;
    const m = meta || {};
    const label = m.university_short || id.toUpperCase();
    const title = [m.university_name_ar, m.university_name_en].filter(Boolean).join(" · ") || label;
    const logos = typeof OST_UNI_LOGOS !== "undefined" ? OST_UNI_LOGOS : null;
    const src = logos && logos[id];
    if (src) {
      return el(
        "span",
        { class: "uni-logo", title },
        el("img", { src, alt: label })
      );
    }
    return el("span", { class: "uni-fallback", title }, label);
  }

  function docThumb(ext) {
    const clean = String(ext || "file").toLowerCase().slice(0, 5);
    return el(
      "div",
      { class: "doc-thumb", "aria-hidden": "true" },
      el(
        "div",
        { class: "doc-lines" },
        el("span", {}),
        el("span", {}),
        el("span", {}),
        el("span", {})
      ),
      el("span", { class: "doc-ext " + clean }, clean)
    );
  }

  return {
    start,
    callTool,
    openLink,
    openFile,
    el,
    svg,
    data,
    resize,
    formatBytes,
    uniBadge,
    docThumb,
    getHostCapabilities: () => hostCapabilities,
    getHostContext: () => hostContext,
  };
})();
