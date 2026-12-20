// Structured JSON logs to stdout — one JSON object per line, `ts`/`level`/
// `msg` first, extra fields after. This is the observability contract the
// App Factory standard expects from an app container (see the template
// README); the OTLP export is deliberately NOT wired here (zero-dependency
// template) — record that as the observability gap it is.
//
// Never pass secret values as fields: log names, paths and counts only.

function emit(level, msg, fields) {
  const line = { ts: new Date().toISOString(), level, msg };
  if (fields) {
    for (const [key, value] of Object.entries(fields)) {
      if (value !== undefined) line[key] = value;
    }
  }
  process.stdout.write(`${JSON.stringify(line)}\n`);
}

export const log = {
  info: (msg, fields) => emit("info", msg, fields),
  warn: (msg, fields) => emit("warn", msg, fields),
  error: (msg, fields) => emit("error", msg, fields),
};
