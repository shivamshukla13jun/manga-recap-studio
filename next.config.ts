import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  allowedDevOrigins: [
    // ngrok tunnel — update if the domain changes on restart
    'overtone-shakily-overbook.ngrok-free.dev',
    '*.ngrok-free.dev',
    '*.ngrok.io',
    'localhost',
    '127.0.0.1',
  ],
  async rewrites() {
    return [
      {
        source: '/public/:path*',
        destination: '/:path*',
      },
    ];
  },
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'Access-Control-Allow-Origin', value: '*' },
          { key: 'Access-Control-Allow-Methods', value: 'GET,POST,PUT,DELETE,OPTIONS,PATCH' },
          { key: 'Access-Control-Allow-Headers', value: '*' },
        ],
      },
    ];
  },
  reactStrictMode: true,
  eslint: {
    ignoreDuringBuilds: true,
  },
  typescript: {
    ignoreBuildErrors: false,
  },
  images: {
    unoptimized: true,
    remotePatterns: [
      {
        protocol: 'https',
        hostname: '**',
        port: '',
        pathname: '/**',
      },
      {
        protocol: 'http',
        hostname: '**',
        port: '',
        pathname: '/**',
      },
    ],
  },
  
  output: 'standalone',
  transpilePackages: ['motion'],
  // Keep multer/minio external — they are plain Node libs and bundling them
  // inside route handlers has caused worker crashes in dev mode.
  // pdfjs-dist must stay external too: the server-side extractor imports its
  // worker via a real Node file:// URL, which webpack would rewrite to a
  // bogus vendor-chunks path if bundled.
  serverExternalPackages: ['minio', 'multer', 'pdfjs-dist', '@echogarden/rnnoise-wasm'],
  webpack: (config, { dev, isServer }) => {
    // @echogarden/rnnoise-wasm's emscripten glue does `await import("module")`
    // inside a Node-only branch — stub it out for the browser bundle.
    if (!isServer) {
      config.resolve.fallback = { ...config.resolve.fallback, module: false };
    }
    // HMR is disabled in AI Studio via DISABLE_HMR env var.
    // Do not modifyâfile watching is disabled to prevent flickering during agent edits.
    if (dev && process.env.DISABLE_HMR === 'true') {
      config.watchOptions = {
        ignored: /.*/,
      };
    }
    return config;
  },
};

export default nextConfig;
