// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

export const WATERMARK_TILE = { width: 480, height: 360 };

function escaped(value: string): string {
    return value.replace(/[<>&'"]/g, (character) => `&#${character.charCodeAt(0)};`);
}

/**
 * A CSS background of diagonal text lines, repeated in a brick pattern over the whole canvas. The fine print
 * goes last, in a smaller size; the tile is tall enough that three lines never touch the next mark.
 * Dark text with a light outline at low opacity stays readable on both white paper and dark photos
 * without hiding the small print annotators have to read.
 */
export function watermarkBackground(
    lines: string[], finePrint = '',
): { backgroundImage: string; backgroundPosition: string } {
    const { width, height } = WATERMARK_TILE;
    const count = lines.length + (finePrint ? 1 : 0);
    const spans = lines.map((line, index) => (
        `<tspan x="0" dy="${index === 0 ? -(count - 1) * 11 : 22}">${escaped(line)}</tspan>`
    )).join('') + (finePrint ? `<tspan x="0" dy="22" font-size="13">${escaped(finePrint)}</tspan>` : '');
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">` +
        `<text transform="translate(${width / 2} ${height / 2}) rotate(-24)" text-anchor="middle" dominant-baseline="middle"` +
        ' font-family="Arial, \'Segoe UI\', Roboto, sans-serif" font-size="17" font-weight="600"' +
        ' fill="#000" fill-opacity="0.16" stroke="#fff" stroke-opacity="0.16" stroke-width="0.7">' +
        `${spans}</text></svg>`;
    const tile = `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`;
    return {
        backgroundImage: `${tile}, ${tile}`,
        backgroundPosition: `0 0, ${width / 2}px ${height / 2}px`,
    };
}

export type CaptureKind = 'print_screen' | 'capture_shortcut' | 'print' | 'tamper' | 'automation';

export interface CaptureCallbacks {
    /** Cover the page at once. */
    hide(): void;
    /** The page may be shown again. */
    reveal(): void;
    report(kind: CaptureKind): void;
}

const MODIFIERS = new Set(['Meta', 'OS', 'Shift', 'Control', 'Alt']);

/**
 * Watches the keys and focus changes that come with a screen capture and returns a function that stops watching.
 *
 * A web page cannot block a screenshot; it can only notice one coming. Every system capture shortcut
 * (Win+Shift+S, Cmd+Shift+3/4/5) starts with Win or Cmd and Shift held together, and those two key presses
 * still reach the page, so the page is covered before the last key is pressed. If no other key reaches the
 * page before the chord ends, the system took it, and the attempt is reported. PrintScreen is covered and
 * reported, and the clipboard is overwritten with the notice. Losing focus (a capture tool opening, another
 * window) covers the page too, without a report.
 *
 * On Windows the Windows key alone covers the page: every Windows capture shortcut but bare PrintScreen
 * starts with it, the page has no use for it, and some browsers never set metaKey for it. The key is
 * tracked by name for the same reason. Bare PrintScreen, which Windows 11 binds to the Snipping Tool,
 * is captured by the system before the page hears anything.
 *
 * Ctrl+Shift+S opens the browser's own page capture (Edge Web Capture, Firefox Screenshots). Browsers hand
 * that key to the page first, so it is cancelled there, the page is covered for a moment and it is reported.
 */
export function watchCapture(
    view: Window, callbacks: CaptureCallbacks, notice: string, revealDelay = 800,
    platform: string = view.navigator.userAgent,
): () => void {
    const windows = /Windows/i.test(platform);
    let timer: number | undefined;
    let chord = false;
    let chordUsed = false;
    let metaHeld = false;
    const hideNow = (): void => {
        view.clearTimeout(timer);
        callbacks.hide();
    };
    const revealLater = (): void => {
        view.clearTimeout(timer);
        timer = view.setTimeout(() => {
            if (!chord && !metaHeld && view.document.hasFocus() && !view.document.hidden) callbacks.reveal();
        }, revealDelay);
    };
    const endChord = (): void => {
        if (chord && !chordUsed) callbacks.report('capture_shortcut');
        chord = false;
    };
    const onKeyDown = (event: KeyboardEvent): void => {
        if (event.key === 'PrintScreen') {
            hideNow();
            return;
        }
        if (event.key === 'Meta' || event.key === 'OS') {
            metaHeld = true;
            if (windows) hideNow();
        }
        if ((event.metaKey || metaHeld) && event.shiftKey) {
            if (!chord) {
                chord = true;
                chordUsed = false;
                hideNow();
            } else if (!MODIFIERS.has(event.key)) {
                chordUsed = true;
            }
            return;
        }
        if (event.ctrlKey && event.shiftKey && !event.altKey && (event.code === 'KeyS' || event.key.toLowerCase() === 's')) {
            event.preventDefault();
            event.stopPropagation();
            hideNow();
            callbacks.report('capture_shortcut');
            revealLater();
            return;
        }
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'p') {
            event.preventDefault();
            event.stopPropagation();
            callbacks.report('print');
        }
    };
    const onKeyUp = (event: KeyboardEvent): void => {
        if (event.key === 'PrintScreen') {
            hideNow();
            view.navigator.clipboard?.writeText(notice).catch(() => undefined);
            callbacks.report('print_screen');
            revealLater();
            return;
        }
        const metaReleased = event.key === 'Meta' || event.key === 'OS';
        if (metaReleased) metaHeld = false;
        if (chord && !((event.metaKey || metaHeld) && event.shiftKey)) {
            endChord();
            revealLater();
        } else if (windows && metaReleased) {
            revealLater();
        }
    };
    const onBlur = (): void => {
        hideNow();
        endChord();
        metaHeld = false;
    };
    const onVisibility = (): void => {
        if (view.document.hidden) hideNow();
        else revealLater();
    };
    const onBeforePrint = (): void => callbacks.report('print');
    view.addEventListener('keydown', onKeyDown, true);
    view.addEventListener('keyup', onKeyUp, true);
    view.addEventListener('blur', onBlur);
    view.addEventListener('focus', revealLater);
    view.addEventListener('beforeprint', onBeforePrint);
    view.document.addEventListener('visibilitychange', onVisibility);
    if (!view.document.hasFocus()) hideNow();
    return () => {
        view.clearTimeout(timer);
        view.removeEventListener('keydown', onKeyDown, true);
        view.removeEventListener('keyup', onKeyUp, true);
        view.removeEventListener('blur', onBlur);
        view.removeEventListener('focus', revealLater);
        view.removeEventListener('beforeprint', onBeforePrint);
        view.document.removeEventListener('visibilitychange', onVisibility);
    };
}

/** What a watermark looks like right after it was drawn, to compare against later. */
export function watermarkState(mark: HTMLElement | null): string | null {
    if (!mark || !mark.isConnected) return null;
    const style = mark.ownerDocument.defaultView?.getComputedStyle(mark);
    if (!style) return null;
    return [mark.style.backgroundImage, style.backgroundImage, style.display, style.visibility, style.opacity,
        style.zIndex, style.position, mark.getBoundingClientRect().width > 0].join('|');
}
