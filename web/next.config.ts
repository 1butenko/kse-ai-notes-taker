import type { NextConfig } from "next";

// The KSE Courses MCP is served under this site's address (https://<web>/mcp) and forwarded
// to the MCP server (MCP_ORIGIN, e.g. its CloudFront URL). OAuth discovery must sit at the
// root of the MCP's host, so its sign-in paths are forwarded too. See docs/dev/mcp.md.
// Production on Vercel defaults to the MCP's CloudFront distribution; elsewhere set MCP_ORIGIN.
const PRODUCTION_MCP = "https://d1ettyy0ntxnix.cloudfront.net";
const mcpOrigin = (
  process.env.MCP_ORIGIN ?? (process.env.VERCEL_ENV === "production" ? PRODUCTION_MCP : "")
).replace(/\/+$/, "");
const MCP_PATHS = [
  "/mcp",
  "/authorize",
  "/token",
  "/register",
  "/revoke",
  "/oauth/:path*",
  "/.well-known/oauth-authorization-server",
  "/.well-known/oauth-protected-resource/:path*",
];

const nextConfig: NextConfig = {
  output: "standalone",
  env: {
    API_PORT: process.env.API_PORT ?? "8000",
  },
  async rewrites() {
    if (!mcpOrigin) return { beforeFiles: [] };
    return {
      beforeFiles: MCP_PATHS.map((source) => ({ source, destination: `${mcpOrigin}${source}` })),
    };
  },
};

export default nextConfig;
