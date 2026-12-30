// Lets Node load the site's TypeScript as it is: imports there leave out ".ts".
import { existsSync } from "node:fs";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";

registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith(".") && context.parentURL) {
      const url = new URL(`${specifier}.ts`, context.parentURL);
      if (existsSync(fileURLToPath(url))) return { url: url.href, shortCircuit: true, format: "module-typescript" };
    }
    return next(specifier, context);
  },
});
globalThis.__DATA_V__ = {};
globalThis.document = { baseURI: "http://localhost/" };
