// Run from cvat: node --experimental-strip-types --test tests/dataset-hub-browser/label-objects.test.mts
import assert from 'node:assert/strict';
import test from 'node:test';
import { labelObjects, labelRegion } from '../../cvat-ui/src/components/dataset-hub/pages/workspace/labelObjects.ts';
import { fieldsFromLabels, kieBoxObjects, kieLabelObjects } from '../../cvat-ui/src/components/dataset-hub/pages/workspace/kie.ts';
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

test('document answers never become page boxes and nullable scopes keep page annotations', () => {
    const result = labelObjects([{ ...entry, task: 'key-information-extraction', annotation_format: 'coco',
        label: { annotations: [
            { id: 1, category_name: 'KIE', text: '{"answer":"shared"}',
                document_annotation: { kind: 'kie', key: 'answer' },
                document_scope: { document_id: 'document', image_ids: [1, 2] } },
            { id: 2, category_name: 'KIE', text: 'Page field', document_scope: null,
                document_annotation: { kind: 'kie', key: 'name' } },
        ] },
    }]);
    assert.equal(result.length, 1);
    assert.equal(result[0].data.text, 'Page field');
});


test('stored KIE labels keep content and canvas numbering across whole-page and located fields', () => {
    const objects = labelObjects([{ ...entry, task: 'key-information-extraction', annotation_format: 'coco', label: {
        annotations: [
            { category_id: 1, document_annotation: { kind: 'kie', key: 'Name' }, text: 'First', cvat_tag_ids: [1] },
            { category_id: 1, document_annotation: { kind: 'kie', key: 'Name' }, text: 'Second', bbox: [10, 20, 30, 40], cvat_shape_ids: [2] },
            { category_id: 2, document_annotation: { kind: 'kie', key: 'Address/City' }, text: 'Hanoi', bbox: [50, 60, 20, 10], cvat_shape_ids: [3] },
        ],
    } }]);
    const fields = fieldsFromLabels(objects);
    assert.deepEqual(fields, { Name: ['First', 'Second'], 'Address/City': 'Hanoi' });
    const located = kieLabelObjects(objects, fields);
    assert.deepEqual(located.map(object => [object.key, object.number, object.identity]), [
        ['kie:0:/Name/1', 2, 'key-information-extraction:2'],
        ['kie:0:/Address~1City', 3, 'key-information-extraction:3'],
    ]);
    assert.deepEqual(labelRegion(located[0], 100, 200), {
        label: 'Name', number: 2, bbox_2d: [100, 100, 400, 300], polygons: [], geometry: undefined, text: 'Second',
    });
    const pageOne = kieBoxObjects({ '/Name/0': [[0, 0, 100, 100]] }, fields, 100, 200, undefined);
    const pageTwo = kieBoxObjects({ '/Address~1City': [[500, 300, 700, 350]] }, fields, 100, 200, undefined);
    assert.equal(pageOne[0].number, 1);
    assert.equal(pageTwo[0].number, 3);
    assert.deepEqual(pageTwo[0].bbox, [50, 60, 20, 10]);
    assert.equal(pageTwo[0].data.text, 'Hanoi');
});
