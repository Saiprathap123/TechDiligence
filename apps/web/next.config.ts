import type { NextConfig } from "next";

const config: NextConfig = {
  // OAuth callback query strings contain one-time codes; omit dev access logs.
  logging: { incomingRequests: false },
  async rewrites() {
    const apiOrigin = process.env.INTERNAL_API_ORIGIN ?? "http://127.0.0.1:8000";
    return [{ source: "/api/v1/intake/validate", destination: `${apiOrigin}/api/v1/intake/validate` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Referrer-Policy", value: "no-referrer" },
    ] }];
  },
};

export default config;
