/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Bind mounts on Linux do not always deliver inotify events, so the dev
  // server polls instead. Without this, hot reload silently stops working in
  // the container and everyone wastes an afternoon.
  webpack: (config) => {
    config.watchOptions = { poll: 1000, aggregateTimeout: 300 };
    return config;
  },
};

export default nextConfig;
