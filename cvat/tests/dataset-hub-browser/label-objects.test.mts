// Run from cvat: node --experimental-strip-types --test tests/dataset-hub-browser/label-objects.test.mts
import assert from 'node:assert/strict';
import test from 'node:test';
import { labelObjects } from '../../cvat-ui/src/components/dataset-hub/pages/workspace/labelObjects.ts';
import type { ImageLabels } from '../../cvat-ui/src/components/dataset-hub/api/types.ts';

const entry: ImageLabels = { annotation_set_id: 'conversation-check', task: 'visual-question-answering',
    annotation_format: 'jsonl', source_system: 'test', created_by: 'test', created_at: '2026-10-06T00:00:00Z',
    review_status: 'accepted', label: {} };

test('both stored conversation formats retain every turn and simple QA still renders', () => {
    const turns = [{ role: 'system', content: 'Use the image.' }, { role: 'user', content: 'First question?' },
        { role: 'assistant', content: 'First answer.' }, { role: 'user', content: 'Second question?' },
        { role: 'assistant', content: 'Second answer.' }];
    for (const field of ['conversations', 'messages']) {
        const label = { images: ['page.png'], [field]: turns };
        const saved = structuredClone(label);
        const result = labelObjects([{ ...entry, label }]);
        assert.equal(result.length, 1);
        assert.equal(result[0].bbox, null);
        for (const turn of turns) assert.ok(String(result[0].data.text).includes(turn.content));
        assert.deepEqual(label, saved);
    }
    const result = labelObjects([{ ...entry, label: { file_name: 'page.png', question: 'Total?', answer: '42' } }]);
    assert.equal(result[0].category, 'Total?');
    assert.equal(result[0].data.text, '42');
});

test('invalid stored labels raise actionable errors instead of publishing partial labels', () => {
    assert.throws(() => labelObjects([{ ...entry, label: { conversations: [
        { role: 'user', content: 'Question?' }, { role: 'assistant', content: 42 },
    ] } }]), /annotation_set_id=conversation-check/);
    assert.throws(() => labelObjects([{ ...entry, label: { file_name: 'page.png', question: 'Question?' } }]), /question\/answer/);
});
