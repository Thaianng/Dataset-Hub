// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

export const WATERMARK_TILE = { width: 440, height: 260 };

interface WatermarkUser {
    accountType?: string;
    partner?: unknown;
}

/** Annotators and partner members see the watermark; Hub staff working on the same job do not. */
export function showsWatermark(user: WatermarkUser | null | undefined): boolean {
    return !!user && (user.accountType === 'annotator' || !!user.partner);
}

function escaped(value: string): string {
    return value.replace(/[<>&'"]/g, (character) => `&#${character.charCodeAt(0)};`);
}

/**
 * A CSS background of diagonal text lines, repeated in a brick pattern over the whole canvas.
 * Dark text with a light outline at low opacity stays readable on both white paper and dark photos
 * without hiding the small print annotators have to read.
 */
export function watermarkBackground(lines: string[]): { backgroundImage: string; backgroundPosition: string } {
    const { width, height } = WATERMARK_TILE;
    const spans = lines.map((line, index) => (
        `<tspan x="0" dy="${index === 0 ? -(lines.length - 1) * 11 : 22}">${escaped(line)}</tspan>`
    )).join('');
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
