export class ApiError extends Error {
  constructor(message, { status = 0, detail = "" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status; // 0 = never reached the server
    this.detail = detail; // raw text from the backend, for a "Details" toggle
  }
}

let tr = null;
/** The i18n provider registers its t() here, so API errors come out in the current language. */
export const setErrorTranslator = (fn) => { tr = fn; };
const msg = (key, fallback, values) => tr?.(key, values) || fallback;
export { msg as translateError };

const GENERIC = {
  401: "common.errors.unauthorized",
  404: "common.errors.not_found",
  409: "common.errors.conflict",
  410: "common.errors.gone",
  422: "common.errors.invalid",
};

// Backend messages written for people (short, one line) pass through; anything technical doesn't.
const readable = (d) => d && d.length <= 160 && !d.includes("\n") && !/traceback|file "|exception|0x[0-9a-f]+/i.test(d);

function messageFor(status, detail) {
  if (readable(detail)) return detail;
  if (status >= 500) return msg("common.errors.server", "Something went wrong on the server. Try again, and check the server log if it keeps happening.");
  return msg(GENERIC[status] ?? "common.errors.generic", "Something went wrong. Try again.");
}

// Pass { signal } in opts to cancel a request. A cancelled request rejects with the original AbortError.
export const api = async (path, opts = {}) => {
  let r;
  try {
    r = await fetch("/api" + path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
      body: opts.body && JSON.stringify(opts.body),
    });
  } catch (e) {
    if (e?.name === "AbortError") throw e;
    throw new ApiError(msg("common.errors.network", "Can't reach the app server. Make sure it's running, then retry."), { detail: "Network error" });
  }
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : "";
    const message = typeof body.message === "string" ? body.message : messageFor(r.status, detail);
    const diagnostic = typeof body.diagnostic === "string" ? body.diagnostic : detail;
    throw new ApiError(message, { status: r.status, detail: diagnostic });
  }
  return r.json();
};

export const errorText = (e) => (e instanceof ApiError ? e.message : e?.message || msg("common.errors.generic", "Something went wrong."));
