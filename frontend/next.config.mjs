/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Allow common local hostnames hitting the Next dev server
  allowedDevOrigins: ["localhost", "127.0.0.1", "www.localhost"],
  async rewrites() {
    // Browser calls /api/* on :3000; Next proxies to the backend service.
    // In Docker this must be the compose service name, not localhost.
    const target = process.env.API_PROXY_TARGET || "http://localhost:8000";
    return [
      {
        source: "/api/:path*",
        destination: `${target}/api/:path*`,
      },
      {
        source: "/healthz",
        destination: `${target}/healthz`,
      },
    ];
  },
};

export default nextConfig;
