import { Message, translate } from './index';

const labels: ReadonlyMap<string, Message> = new Map<string, Message>([
    ['project', 'Project'],
    ['Project', 'Project'],
    ['task', 'Task'],
    ['Task', 'Task'],
    ['job', 'Job'],
    ['Job', 'Job'],
    ['dataset', 'Dataset'],
    ['Dataset', 'Dataset'],
    ['annotations', 'Annotations'],
    ['Annotations', 'Annotations'],
    ['local', 'Local'],
    ['cloud_storage', 'Cloud storage'],
    ['cloud', 'Cloud'],

    ['any', 'Any shape'],
    [
        'Standard',
        'Standard',
    ],
    [
        'Standard 3D',
        'Standard 3D',
    ],
    [
        'Attribute annotation',
        'Attribute annotation',
    ],
    [
        'Single shape',
        'Single shape',
    ],
    [
        'Tag annotation',
        'Tag annotation',
    ],
    [
        'Review',
        'Review',
    ],
    [
        'Audio annotation',
        'Audio annotation',
    ],
    [
        'Instance',
        'Instance',
    ],
    [
        'Group',
        'Group',
    ],
    [
        'ID - descent',
        'ID - descent',
    ],
    [
        'ID - ascent',
        'ID - ascent',
    ],
    [
        'Updated time',
        'Updated time',
    ],
    [
        'Detection',
        'Detection',
    ],
    [
        'Classification',
        'Classification',
    ],
    [
        'Image-to-Text',
        'Image-to-Text',
    ],
    [
        'Standard workspace',
        'Standard workspace',
    ],
    [
        'Changed label',
        'Changed label',
    ],
    [
        'Changed attributes',
        'Changed attributes',
    ],
    [
        'Changed points',
        'Changed points',
    ],
    [
        'Object rotated',
        'Object rotated',
    ],
    [
        'Changed outside',
        'Changed outside',
    ],
    [
        'Changed occluded',
        'Changed occluded',
    ],
    [
        'Changed z-order',
        'Changed z-order',
    ],
    [
        'Changed keyframe',
        'Changed keyframe',
    ],
    [
        'Changed lock',
        'Changed lock',
    ],
    [
        'Changed pinned',
        'Changed pinned',
    ],
    [
        'Changed color',
        'Changed color',
    ],
    [
        'Changed hidden',
        'Changed hidden',
    ],
    [
        'Changed source',
        'Changed source',
    ],
    [
        'Changed skeleton',
        'Changed skeleton',
    ],
    [
        'Changed audio position',
        'Changed audio position',
    ],
    [
        'Changed audio intervals',
        'Changed audio intervals',
    ],
    [
        'Merged objects',
        'Merged objects',
    ],
    [
        'Joined objects',
        'Joined objects',
    ],
    [
        'Sliced object',
        'Sliced object',
    ],
    [
        'Splitted track',
        'Splitted track',
    ],
    [
        'Grouped objects',
        'Grouped objects',
    ],
    [
        'Created objects',
        'Created objects',
    ],
    [
        'Removed object',
        'Removed object',
    ],
    [
        'Removed frame',
        'Removed frame',
    ],
    [
        'Restored frame',
        'Restored frame',
    ],
    [
        'Commit annotations',
        'Commit annotations',
    ],
    [
        'GENERAL',
        'GENERAL',
    ],
    [
        'ANNOTATION_PAGE',
        'ANNOTATION_PAGE',
    ],
    [
        'OBJECTS_SIDEBAR',
        'OBJECTS_SIDEBAR',
    ],
    [
        'STANDARD_WORKSPACE',
        'STANDARD_WORKSPACE',
    ],
    [
        'STANDARD_WORKSPACE_CONTROLS',
        'STANDARD_WORKSPACE_CONTROLS',
    ],
    [
        'ATTRIBUTE_ANNOTATION_WORKSPACE',
        'ATTRIBUTE_ANNOTATION_WORKSPACE',
    ],
    [
        'SINGLE_SHAPE_ANNOTATION_WORKSPACE',
        'SINGLE_SHAPE_ANNOTATION_WORKSPACE',
    ],
    [
        'TAG_ANNOTATION_WORKSPACE',
        'TAG_ANNOTATION_WORKSPACE',
    ],
    [
        'REVIEW_WORKSPACE_CONTROLS',
        'REVIEW_WORKSPACE_CONTROLS',
    ],
    [
        '3D_ANNOTATION_WORKSPACE',
        '3D_ANNOTATION_WORKSPACE',
    ],
    [
        '3D_ANNOTATION_WORKSPACE_CONTROLS',
        '3D_ANNOTATION_WORKSPACE_CONTROLS',
    ],
    [
        'AUDIO_WORKSPACE_CONTROLS',
        'AUDIO_WORKSPACE_CONTROLS',
    ],
    [
        'LABELS_EDITOR',
        'LABELS_EDITOR',
    ],
    [
        'rectangle',
        'Rectangle',
    ],
    [
        'polygon',
        'Polygon',
    ],
    [
        'polyline',
        'Polyline',
    ],
    [
        'points',
        'Points',
    ],
    [
        'ellipse',
        'Ellipse',
    ],
    [
        'cuboid',
        'Cuboid',
    ],
    [
        'skeleton',
        'Skeleton',
    ],
    [
        'mask',
        'Mask',
    ],
    [
        'shape',
        'Shape',
    ],
    [
        'track',
        'Track',
    ],
    [
        'tag',
        'Tag',
    ],
    [
        'audio',
        'Audio',
    ],
    [
        'instance',
        'Instance',
    ],
    [
        'group',
        'Group',
    ],
    [
        'label',
        'Label',
    ],
    [
        'new',
        'new',
    ],
    [
        'in progress',
        'in progress',
    ],
    [
        'rejected',
        'rejected',
    ],
    [
        'completed',
        'completed',
    ],
    [
        'annotation',
        'annotation',
    ],
    [
        'validation',
        'validation',
    ],
    [
        'acceptance',
        'acceptance',
    ],
    [
        'manual',
        'manual',
    ],
    [
        'auto',
        'auto',
    ],
    [
        'consensus',
        'consensus',
    ],
    [
        'semi-auto',
        'semi-auto',
    ],
    [
        'file',
        'file',
    ],
    [
        'interval',
        'Audio interval',
    ],
    [
        'Label',
        'Label',
    ],
    [
        'Layer',
        'Layer',
    ],
    [
        'Label name',
        'Label name',
    ],
    [
        'ID - descendant',
        'ID - descent',
    ],
    [
        'ID - ascendant',
        'ID - ascent',
    ],
    [
        'ID',
        'ObjectID',
    ],
    [
        'Updated',
        'Last updated',
    ],
]);

/** Translate system values only; user-defined names must retain their original text. */
export function translateValue(value: string): string {
    const message = labels.get(value);
    if (!message) {
        throw new Error(`No interface translation is registered for system value "${value}".`);
    }
    return translate(message);
}
