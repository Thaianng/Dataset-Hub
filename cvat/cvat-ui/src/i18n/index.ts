import messages from './messages.json';
import { language } from './language';

export type Message = keyof typeof messages;

export function translate(message: Message): string {
    return messages[message][language];
}

export function formatMessage(message: Message, values: readonly string[]): string {
    return translate(message).replace(/\{(\d+)\}/g, (placeholder: string, index: string): string => {
        const value = values[Number(index)];
        if (typeof value !== 'string') {
            throw new Error(`Missing value for ${placeholder} in interface message "${message}".`);
        }
        return value;
    });
}
