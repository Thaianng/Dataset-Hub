// Lets node --test import UI modules that use the bundler's "i18n" alias:
//   node --experimental-strip-types --import ./tests/dataset-hub-browser/i18n-loader.mjs --test <file>
// HUB_UI_LANGUAGE=en selects English, as ?uiLanguage=en does in the browser.
import { register } from 'node:module';

globalThis.window ??= {
    location: { href: `http://localhost/?uiLanguage=${process.env.HUB_UI_LANGUAGE ?? 'vi'}` },
    localStorage: { getItem: () => null },
};
register('./i18n-hooks.mjs', import.meta.url);
