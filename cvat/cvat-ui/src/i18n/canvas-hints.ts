import { Message, translate } from './index';

const hints: ReadonlyMap<string, Message> = new Map<string, Message>([
    [
        'Set initial point on the shape contour',
        'Set initial point on the shape contour',
    ],
    [
        'Slicing line must not intersect itself',
        'Slicing line must not intersect itself',
    ],
    [
        'Slicing line must not intersect contour more than twice',
        'Slicing line must not intersect contour more than twice',
    ],
    [
        'Set more points within the shape contour, if necessary. Intersect contour at another point to slice',
        'Set more points within the shape contour, if necessary. Intersect contour at another point to slice',
    ],
    [
        'Hold <Shift> to enable slip mode',
        'Hold <Shift> to enable slip mode',
    ],
    [
        'Do <Right Click> to cancel the latest point',
        'Do <Right Click> to cancel the latest point',
    ],
    [
        'Getting shape contour',
        'Getting shape contour',
    ],
    [
        'Click a mask or polygon shape you would like to slice',
        'Click a mask or polygon shape you would like to slice',
    ],
    [
        'Click polygons or masks you would like to join together. To unselect click selected shape one more time',
        'Click polygons or masks you would like to join together. To unselect click selected shape one more time',
    ],
    [
        'Draw rectangle prompts',
        'Draw rectangle prompts',
    ],
    [
        'Hold <Mouse Wheel> to drag the image',
        'Hold <Mouse Wheel> to drag the image',
    ],
    [
        'Click <Left Button> to add a positive point',
        'Click <Left Button> to add a positive point',
    ],
    [
        'Click <Right Button> to add a negative point',
        'Click <Right Button> to add a negative point',
    ],
    [
        'Draw point prompts',
        'Draw point prompts',
    ],
]);

/** Localize built-in canvas instructions and preserve model-provided text. */
export function translateCanvasHint(content: string): string {
    const message = hints.get(content);
    return message ? translate(message) : content;
}
