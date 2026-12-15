// Local development: `next dev` (Turbopack) on the host, against the api in Docker (`make up`).
// Running Next outside Docker avoids Docker Desktop's slow file share and file-watch polling.
//   npm run dev:local [-- next dev flags]
//
// Takes the sign-in settings from the repo's .env, and only those: the root .env also holds
// the worker's settings (its API_URL points inside Docker), which must not reach the web.
import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseEnv } from "node:util";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const envFile = resolve(web, "../.env");
const root = existsSync(envFile) ? parseEnv(readFileSync(envFile, "utf8")) : {};

const SHARED = [
  "API_PORT",
  "API_AUTH_SECRET",
  "AUTH_SECRET",
  "AUTH_GOOGLE_ID",
  "AUTH_GOOGLE_SECRET",
  "AUTH_ALLOWED_DOMAINS",
];
const env = { ...process.env };
for (const key of SHARED) {
  if (env[key] === undefined && root[key] !== undefined) env[key] = root[key];
}
const apiPort = env.API_PORT ?? "8000";
env.API_URL ??= `http://localhost:${apiPort}`;
env.AUTH_URL ??= "http://localhost:3000";
env.AUTH_TRUST_HOST ??= "true";

if (!existsSync(envFile)) console.warn(`No ${envFile}: sign-in settings are missing.`);

const next = createRequire(import.meta.url).resolve("next/dist/bin/next");
const child = spawn(process.execPath, [next, "dev", ...process.argv.slice(2)], {
  cwd: web,
  env,
  stdio: "inherit",
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
child.on("exit", (code, signal) => process.exit(code ?? (signal ? 1 : 0)));
