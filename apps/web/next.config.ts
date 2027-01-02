import type { NextConfig } from "next";

if (
  process.env.NEXT_PUBLIC_STUDIO === "1" &&
  (!process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY?.startsWith(
    "sb_publishable_",
  ) ||
    !process.env.NEXT_PUBLIC_SUPABASE_URL?.startsWith("https://"))
)
  throw Error("Studio requires an HTTPS Supabase URL and sb_publishable_ key");
const apiTarget = (
  process.env.API_INTERNAL_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async redirects() {
    return process.env.NEXT_PUBLIC_STUDIO === "1"
      ? [
          { source: "/", destination: "/buyers", permanent: false },
          {
            source: "/:path((?!buyers|api|_next|favicon.ico).*)",
            destination: "/buyers",
            permanent: false,
          },
        ]
      : [];
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${apiTarget}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
