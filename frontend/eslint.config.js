// npm run lint. Formatting is Prettier's job (npm run format), so no style rules here.
// eslint-plugin-react isn't used: it doesn't support ESLint 10 yet, and ESLint 10's no-unused-vars
// already counts a component used in JSX as used.
import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";

export default defineConfig([
  globalIgnores(["dist/", "coverage/", "public/mediapipe/"]), // mediapipe: copied in (scripts/mediapipe-assets.mjs)
  {
    files: ["**/*.{js,jsx}"],
    extends: [js.configs.recommended],
    plugins: { "react-hooks": reactHooks },
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: globals.browser,
    },
    rules: {
      // Only the two classic hooks rules for now. The plugin's React Compiler rules
      // (recommended-latest) can be turned on later, one at a time.
      "react-hooks/rules-of-hooks": "error",
      // useLoad(load, deps) takes deps like useEffect, so its calls are checked the same way.
      "react-hooks/exhaustive-deps": ["error", { additionalHooks: "^useLoad$" }],
      // `const { a, ...rest } = x` is the usual way to drop a field.
      "no-unused-vars": ["error", { ignoreRestSiblings: true, caughtErrors: "none" }],
    },
  },
  {
    files: ["test/**", "e2e/**", "scripts/**", "*.config.js"],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
  },
  // Playwright fixtures pass their value to a callback named `use`, which isn't React's use().
  { files: ["e2e/**"], rules: { "react-hooks/rules-of-hooks": "off" } },
]);
