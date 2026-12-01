// Run from cvat: npm run test:hub-handoff
import assert from 'node:assert/strict';
import test from 'node:test';
import {
    compareHandoff, wordDiff, type DiffObject,
} from '../../cvat-ui/src/components/dataset-hub/components/handoffDiff.ts';

function box(label: string, points: number[], attributes: Record<string, string> = {}, clientID: number | null = null): DiffObject {
    return { clientID, kind: 'shape', type: 'rectangle', label, points, rotation: 0, attributes };
}

test('untouched objects are unchanged even when the annotator reordered them or saving rounded coordinates', () => {
    const before = [box('paragraph', [10, 10, 100, 50], { content: 'A' }), box('title', [10, 60, 100, 90], { content: 'B' })];
    const after = [box('title', [10.2, 60, 100, 89.7], { content: 'B' }, 2), box('paragraph', [10, 10, 100, 50], { content: 'A' }, 1)];
    assert.deepEqual(compareHandoff(before, after), { changes: [], unchanged: 2 });
});

test('a moved, relabelled box with edited text is one modification that keeps its canvas object', () => {
    const before = [box('paragraph', [10, 10, 100, 50], { content: 'DATE : 03-05-95' })];
    const after = [box('title', [14, 10, 104, 52], { content: 'DATE : 03-05-96' }, 7)];
    const { changes, unchanged } = compareHandoff(before, after);
    assert.equal(unchanged, 0);
    assert.equal(changes.length, 1);
    assert.equal(changes[0].kind, 'modified');
    assert.equal(changes[0].after?.clientID, 7);
    assert.deepEqual(changes[0].label, { before: 'paragraph', after: 'title' });
    assert.equal(changes[0].moved, true);
    assert.deepEqual(changes[0].attributes, [{ name: 'content', before: 'DATE : 03-05-95', after: 'DATE : 03-05-96' }]);
});

test('deleted and drawn boxes are reported apart from edits, and an unchanged neighbour is not stolen', () => {
    const kept = box('paragraph', [0, 0, 50, 50], { content: 'same' });
    const before = [kept, box('paragraph', [60, 0, 110, 50], { content: 'old' }), box('table', [200, 200, 300, 300])];
    const after = [
        box('paragraph', [0, 0, 50, 50], { content: 'same' }, 1),
        box('paragraph', [58, 0, 110, 50], { content: 'new' }, 2),
        box('figure', [400, 400, 450, 450], {}, 3),
    ];
    const { changes, unchanged } = compareHandoff(before, after);
    assert.equal(unchanged, 1);
    assert.deepEqual(changes.map((change) => [change.kind, change.before?.label ?? null, change.after?.clientID ?? null]), [
        ['modified', 'paragraph', 2], ['added', null, 3], ['removed', 'table', null],
    ]);
});

test('a box moved away from its hand-off position is a deletion plus a new box', () => {
    const { changes } = compareHandoff([box('paragraph', [0, 0, 10, 10])], [box('paragraph', [500, 500, 510, 510], {}, 4)]);
    assert.deepEqual(changes.map((change) => change.kind), ['added', 'removed']);
});

test('each hand-off box pairs with its best overlapping edit, not the first one found', () => {
    const before = [box('a', [0, 0, 100, 100]), box('b', [50, 0, 150, 100])];
    const after = [box('b', [52, 0, 152, 100], {}, 2), box('a', [2, 0, 102, 100], {}, 1)];
    const { changes } = compareHandoff(before, after);
    assert.deepEqual(changes.map((change) => [change.before?.label, change.after?.clientID, change.label]), [
        ['a', 1, null], ['b', 2, null],
    ]);
});

test('whole-image tags pair by label and report attribute edits', () => {
    const tag = (label: string, attributes: Record<string, string>, clientID: number | null = null): DiffObject => ({
        clientID, kind: 'tag', type: 'tag', label, points: [], rotation: 0, attributes,
    });
    const { changes } = compareHandoff([tag('QA', { answer: '42' })], [tag('QA', { answer: '43' }, 9)]);
    assert.equal(changes.length, 1);
    assert.equal(changes[0].moved, false);
    assert.deepEqual(changes[0].attributes, [{ name: 'answer', before: '42', after: '43' }]);
});

test('word diff marks only the edited words and reproduces both texts', () => {
    const before = 'Tổng cộng: 1.200.000 VND\nNgày 03-05-95';
    const after = 'Tổng cộng: 1.250.000 VND\nNgày 03-05-95 (đã sửa)';
    const parts = wordDiff(before, after);
    assert.equal(parts.filter((part) => part.op !== 'ins').map((part) => part.text).join(''), before);
    assert.equal(parts.filter((part) => part.op !== 'del').map((part) => part.text).join(''), after);
    assert.deepEqual(parts.filter((part) => part.op !== 'same').map((part) => [part.op, part.text.trim()]), [
        ['del', '1.200.000'], ['ins', '1.250.000'], ['ins', '(đã sửa)'],
    ]);
    assert.deepEqual(wordDiff('', 'mới'), [{ op: 'ins', text: 'mới' }]);
    assert.deepEqual(wordDiff('cũ', ''), [{ op: 'del', text: 'cũ' }]);
    assert.deepEqual(wordDiff('giống', 'giống'), [{ op: 'same', text: 'giống' }]);
});

test('very long texts fall back to a whole replacement instead of an unbounded table', () => {
    const before = Array.from({ length: 3000 }, (_, index) => `a${index}`).join(' ');
    const after = Array.from({ length: 3000 }, (_, index) => `b${index}`).join(' ');
    assert.deepEqual(wordDiff(before, after), [{ op: 'del', text: before }, { op: 'ins', text: after }]);
});
