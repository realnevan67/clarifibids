import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const { CLARIFIBIDS_API_PROXY } = loadEnv(
    mode,
    process.cwd(),
    "CLARIFIBIDS_",
  );

  return {
    plugins: [react()],
    server: {
      proxy: CLARIFIBIDS_API_PROXY
        ? { "/api": CLARIFIBIDS_API_PROXY }
        : undefined,
    },
  };
});
