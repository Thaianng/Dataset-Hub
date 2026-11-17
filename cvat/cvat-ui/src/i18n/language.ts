export type Language = 'vi' | 'en';

export const LANGUAGE_STORAGE_KEY = 'dataset-hub-language';
export const LANGUAGE_QUERY_PARAMETER = 'uiLanguage';

export function parseLanguage(value: string | null): Language {
    if (value === null) return 'vi';
    if (value === 'vi' || value === 'en') return value;
    throw new Error(`Unsupported interface language "${value}". Select "vi" or "en".`);
}

export function readLanguage(): Language {
    const requested = new URL(window.location.href).searchParams.get(LANGUAGE_QUERY_PARAMETER);
    return parseLanguage(requested ?? window.localStorage.getItem(LANGUAGE_STORAGE_KEY));
}

export const language: Language = readLanguage();
export const intlLocale: string = language === 'vi' ? 'vi-VN' : 'en-US';
