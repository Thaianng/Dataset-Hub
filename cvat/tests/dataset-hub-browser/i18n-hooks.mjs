// Module hooks for i18n-loader.mjs: the "i18n" alias, extensionless TypeScript imports and JSON messages.
const i18n = new URL('../../cvat-ui/src/i18n/index.ts', import.meta.url).href;

export async function resolve(specifier, context, nextResolve) {
    if (specifier === 'i18n') return { url: i18n, shortCircuit: true };
    if (specifier === 'i18n/language') return { url: new URL('language.ts', i18n).href, shortCircuit: true };
    if (specifier.startsWith('.') && context.parentURL?.includes('/cvat-ui/src/') && !/\.[a-z]+$/.test(specifier)) {
        return nextResolve(`${specifier}.ts`, context);
    }
    return nextResolve(specifier, context);
}

export async function load(url, context, nextLoad) {
    if (url.endsWith('.json')) return nextLoad(url, { ...context, importAttributes: { type: 'json' } });
    return nextLoad(url, context);
}
