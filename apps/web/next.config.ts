import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // A self-contained server bundle for the container image (infra/docker/web.Dockerfile).
  output: "standalone",
  // Do not advertise the framework in a response header.
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
