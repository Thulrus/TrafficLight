import { defineConfig } from 'vite';

// A relative base lets the same build serve from a GitHub Pages project path
// (/TrafficLight/) or from the root of any other static host.
export default defineConfig({
  base: './',
  build: { target: 'es2022' },
});
