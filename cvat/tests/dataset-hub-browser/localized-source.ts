import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';

function moduleURL(source: string): string {
    return `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`;
}

/** Resolve the production locale modules for browser tests that import source through a Blob. */
export function localizedSource(source: string): string {
    const directory = new URL('../../cvat-ui/src/i18n/', import.meta.url);
    const language = moduleURL(stripTypeScriptTypes(readFileSync(new URL('language.ts', directory), 'utf8')));
    const messages = moduleURL(`export default ${readFileSync(new URL('messages.json', directory), 'utf8')};`);
    const translator = moduleURL(stripTypeScriptTypes(readFileSync(new URL('index.ts', directory), 'utf8'))
        .replace("'./messages.json'", JSON.stringify(messages))
        .replace("'./language'", JSON.stringify(language)));
    return source.replace("'i18n'", JSON.stringify(translator));
}
