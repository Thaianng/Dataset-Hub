// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

import { translate } from 'i18n';
import {
    Label, LabelType, ObjectState, ObjectType, ShapeType,
} from 'cvat-core-wrapper';

export type AnnotationTask = 'all' | 'kie' | 'detection' | 'ocr' | 'qa' | 'segmentation' | 'classification';

export const annotationTaskNames: Record<AnnotationTask, string> = {
    all: translate('Tất cả'),
    kie: 'KIE',
    detection: translate('Detection'),
    ocr: 'OCR',
    qa: translate('QA'),
    segmentation: translate('Segmentation'),
    classification: translate('Classification'),
};

export function labelTasks(label: Label): AnnotationTask[] {
    if (label.name === 'KIE' || label.attributes.some((attribute) => attribute.name === 'kie_key')) return ['kie'];
    if (label.name === 'QA') return ['qa'];
    if (label.name === 'OCR') return ['ocr'];
    if (label.type === LabelType.TAG) return [label.name === 'OCR' ? 'ocr' : 'classification'];
    if (label.type === LabelType.ANY) return ['detection', 'segmentation', 'classification'];
    if ([LabelType.POLYGON, LabelType.MASK].includes(label.type)) return ['segmentation'];
    return ['detection'];
}

export function annotationTask(state: ObjectState): AnnotationTask {
    const tasks = labelTasks(state.label);
    if (tasks[0] === 'kie' || tasks[0] === 'qa') return tasks[0];
    if (state.objectType === ObjectType.TAG) return state.label.name === 'OCR' ? 'ocr' : 'classification';
    if ([ShapeType.POLYGON, ShapeType.MASK].includes(state.shapeType)) return 'segmentation';
    return 'detection';
}

export function availableAnnotationTasks(
    labels: Label[], states: ObjectState[], categories: string[],
): AnnotationTask[] {
    const configured: Record<string, AnnotationTask> = {
        'key-information-extraction': 'kie',
        'object-detection': 'detection',
        'zero-shot-object-detection': 'detection',
        'text-detection': 'detection',
        'text-recognition': 'ocr',
        'visual-question-answering': 'qa',
        'image-segmentation': 'segmentation',
        'image-classification': 'classification',
    };
    const enabled = new Set([...labels.flatMap(labelTasks), ...states.map(annotationTask),
        ...categories.flatMap((category) => (configured[category] ? [configured[category]] : []))]);
    return (Object.keys(annotationTaskNames) as AnnotationTask[]).filter((task) => task === 'all' || enabled.has(task));
}

export function matchesAnnotationTask(state: ObjectState, task: AnnotationTask): boolean {
    return task === 'all' || annotationTask(state) === task;
}

export function taskLabels(labels: Label[], task: AnnotationTask): Label[] {
    return labels.filter((label) => !['KIE', 'QA'].includes(label.name) &&
        (task === 'all' || labelTasks(label).includes(task)));
}

export function taskAllowsShape(task: AnnotationTask, shape: ShapeType): boolean {
    if (['qa', 'ocr', 'classification'].includes(task)) return false;
    if (task === 'all' || task === 'kie') return true;
    const segmentation = [ShapeType.POLYGON, ShapeType.MASK].includes(shape);
    return task === 'segmentation' ? segmentation : !segmentation;
}

export function taskDrawingLabels(labels: Label[], task: AnnotationTask, shape: ShapeType): Label[] {
    return taskAllowsShape(task, shape) ? taskLabels(labels, task).filter((label) => (
        !label.hasParent && (shape === ShapeType.SKELETON ? label.type === LabelType.SKELETON :
            label.type === LabelType.ANY || label.type as string === shape)
    )) : [];
}

export function taskTagLabels(labels: Label[], task: AnnotationTask): Label[] {
    if (!['all', 'kie', 'ocr', 'classification'].includes(task)) return [];
    return taskLabels(labels, task).filter((label) => [LabelType.ANY, LabelType.TAG].includes(label.type));
}
