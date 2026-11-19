// Run from cvat: npm run test:hub-labels (HUB_UI_LANGUAGE=en for English)
import assert from 'node:assert/strict';
import test from 'node:test';
import {
    attributeChanges, attributeRows, comparableLabels, compareLabels, labelObjects, labelRegion,
} from '../../cvat-ui/src/components/dataset-hub/pages/workspace/labelObjects.ts';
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

const yes = process.env.HUB_UI_LANGUAGE === 'en' ? 'Yes' : 'Có';
const no = process.env.HUB_UI_LANGUAGE === 'en' ? 'No' : 'Không';

test('custom attributes read as plain rows sorted by name', () => {
    assert.deepEqual(attributeRows({ quality: 'blurry', handwritten: true, legible: false, angle: -12.5, note: '' }), [
        ['angle', '-12.5'], ['handwritten', yes], ['legible', no], ['note', '—'], ['quality', 'blurry']]);
    assert.deepEqual(attributeRows(undefined), []);
    assert.deepEqual(attributeRows(['not', 'an', 'object']), []);
});

test('boxes and whole-image tags carry their attributes to the label cards', () => {
    const [box] = labelObjects([{ ...entry, task: 'object-detection', annotation_format: 'coco', label: { annotations: [
        { id: 1, category_name: 'paragraph', bbox: [10, 10, 50, 20], text: 'x', attributes: { quality: 'blurry', angle: 30 } },
    ] } }]);
    assert.deepEqual(labelRegion(box, 100, 100).attributes, [['angle', '30'], ['quality', 'blurry']]);
    const tags = labelObjects([{ ...entry, task: 'image-classification', annotation_format: 'jsonl',
        label: { file_name: 'page.png', labels: ['invoice', 'stamped'], attributes: { invoice: { language: 'en' } } } }]);
    assert.deepEqual(tags.map((tag) => labelRegion(tag, 100, 100).attributes), [[['language', 'en']], undefined]);
    const [answer] = labelObjects([{ ...entry, label: { file_name: 'page.png', question: 'Total?', answer: '42',
        attributes: { confident: false } } }]);
    assert.deepEqual(labelRegion(answer, 100, 100).attributes, [['confident', no]]);
});

test('an attribute edit is one modified label listing only the changed values', () => {
    const coco = (attributes: object) => labelObjects([{ ...entry, task: 'object-detection', annotation_format: 'coco',
        label: { annotations: [{ id: 1, category_name: 'paragraph', bbox: [10, 10, 50, 20], cvat_shape_ids: [7], attributes }] } }]);
    const before = coco({ quality: 'clear', handwritten: false, note: 'a' });
    const after = coco({ quality: 'blurry', handwritten: true, note: 'a' });
    const changes = compareLabels(before, after);
    assert.deepEqual(changes.map((change) => change.kind), ['modified']);
    assert.deepEqual(attributeChanges(changes[0].before!, changes[0].after!), [
        { name: 'handwritten', before: no, after: yes }, { name: 'quality', before: 'clear', after: 'blurry' }]);
    assert.deepEqual(compareLabels(before, coco({ quality: 'clear', handwritten: false, note: 'a' })), []);
    const tag = (language: string) => labelObjects([{ ...entry, task: 'image-classification', annotation_format: 'jsonl',
        label: { file_name: 'page.png', labels: ['invoice'], attributes: { invoice: { language } } } }]);
    const [tagChange] = compareLabels(tag('vi'), tag('en'));
    assert.equal(tagChange.kind, 'modified');
    assert.deepEqual(attributeChanges(tagChange.before!, tagChange.after!), [{ name: 'language', before: 'vi', after: 'en' }]);
});

test('version comparison lists changes for COCO and the record tasks it can read', () => {
    assert.equal(comparableLabels([{ ...entry, annotation_format: 'coco' }, { ...entry, task: 'image-classification' }]), true);
    assert.equal(comparableLabels([{ ...entry, task: 'image-feature-extraction', annotation_format: 'parquet' }]), false);
    assert.equal(comparableLabels([{ ...entry, task: 'text-classification' }]), false);
});
