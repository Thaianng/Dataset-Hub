// Copyright (C) 2020-2022 Intel Corporation
// Copyright (C) CVAT.ai Corporation
//
// SPDX-License-Identifier: MIT

import { formatMessage, translate } from 'i18n';
import React, { useEffect, useMemo } from 'react';
import { useDispatch, useSelector } from 'react-redux';
import { shallowEqual } from 'utils/redux';
import message from 'antd/lib/message';

import { LabelType, ObjectType, ShapeType } from 'cvat-core-wrapper';
import { CombinedState } from 'reducers';
import { rememberObject, updateAnnotationsAsync } from 'actions/annotation-actions';
import LabelItemContainer from 'containers/annotation-page/standard-workspace/objects-side-bar/label-item';
import GlobalHotKeys, { KeyMapItem } from 'utils/mousetrap-react';
import Text from 'antd/lib/typography/Text';
import { ShortcutScope } from 'utils/enums';
import { registerComponentShortcuts } from 'actions/shortcuts-actions';
import { subKeyMap } from 'utils/component-subkeymap';
import { useResetShortcutsOnUnmount } from 'utils/hooks';
import { getCVATStore } from 'cvat-store';
import { taskLabels, taskAllowsShape } from 'utils/annotation-task';

const componentShortcuts: Record<string, KeyMapItem> = {};

const makeKey = (index: number): string => `SWITCH_LABEL_${index}`;

for (const index of [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]) {
    componentShortcuts[makeKey(index)] = {
        name: translate('Switch label'),
        description: translate('Change label of a selected object or default label of the next created object if no one object is activated'),
        sequences: [`ctrl+${index}`],
        nonActive: true,
        scope: ShortcutScope.OBJECTS_SIDEBAR,
    };
}

registerComponentShortcuts(componentShortcuts);

function LabelsListComponent(): JSX.Element {
    const dispatch = useDispatch();

    const { jobLabels, keyMap, taskContext } = useSelector((state: CombinedState) => ({
        jobLabels: state.annotation.job.labels,
        keyMap: state.shortcuts.keyMap,
        taskContext: state.annotation.taskContext,
    }), shallowEqual);
    const labels = useMemo(() => taskLabels(jobLabels, taskContext), [jobLabels, taskContext]);

    const labelIDs = labels.map((label: any): number => label.id);

    useResetShortcutsOnUnmount(componentShortcuts);

    const keyToLabelMapping = Object.fromEntries(
        labelIDs.slice(0, 10).map((labelID: number, idx: number) => [(idx + 1) % 10, labelID]),
    );

    useEffect(() => {
        const updatedComponentShortcuts = Object.keys(componentShortcuts).reduce<Record<string, KeyMapItem>>(
            (shortcuts, key) => ({
                ...shortcuts,
                [key]: {
                    ...componentShortcuts[key],
                    sequences: keyMap[key]?.sequences ?? componentShortcuts[key].sequences,
                },
            }),
            {},
        );
        for (const [index, labelID] of Object.entries(keyToLabelMapping)) {
            if (labelID) {
                const labelName = labels.find((label: any) => label.id === labelID)?.name;
                const key = makeKey(+index);
                updatedComponentShortcuts[key] = {
                    ...updatedComponentShortcuts[key],
                    nonActive: false,
                    name: formatMessage('Switch label to {0}', [String(labelName)]),
                    description: formatMessage('Changes the label to {0} for the activated object or for the next drawn object if no objects are activated', [String(labelName)]),
                };
            }
        }

        registerComponentShortcuts(updatedComponentShortcuts);
    }, [labels]);

    const handleHelper = (event: KeyboardEvent, index: number): void => {
        if (event) event.preventDefault();
        const labelID = keyToLabelMapping[index];
        const label = labels.find((_label: any) => _label.id === labelID)!;
        if (Number.isInteger(labelID) && label) {
            const relevantAppState = getCVATStore().getState();
            const { states, activatedStateID } = relevantAppState.annotation.annotations;
            const { activeShapeType, activeObjectType } = relevantAppState.annotation.drawing;

            if (Number.isInteger(activatedStateID)) {
                const activatedState = states.filter((state: any) => state.clientID === activatedStateID)[0];
                const bothAreTags = activatedState.objectType === ObjectType.TAG && label.type === LabelType.TAG;
                const labelIsApplicable = label.type === LabelType.ANY ||
                    (activatedState.shapeType === label.type && activatedState.shapeType !== ShapeType.SKELETON) ||
                    bothAreTags;
                if (activatedState && labelIsApplicable) {
                    activatedState.label = label;
                    dispatch(updateAnnotationsAsync([activatedState]));
                }
            } else {
                if (label.type === LabelType.TAG) {
                    dispatch(rememberObject({ activeLabelID: labelID, activeObjectType: ObjectType.TAG }, false));
                } else if (label.type === LabelType.MASK) {
                    dispatch(rememberObject({
                        activeLabelID: labelID,
                        activeObjectType: ObjectType.SHAPE,
                        activeShapeType: ShapeType.MASK,
                    }, false));
                } else {
                    let nextObjectType = activeObjectType;
                    if (['ocr', 'classification'].includes(taskContext)) nextObjectType = ObjectType.TAG;
                    else if (activeObjectType === ObjectType.TAG) nextObjectType = ObjectType.SHAPE;
                    let nextShapeType: ShapeType | null = label.type as unknown as ShapeType;
                    if (nextObjectType === ObjectType.TAG) nextShapeType = null;
                    else if (label.type === LabelType.ANY) {
                        nextShapeType = taskContext === 'segmentation' ? ShapeType.POLYGON : ShapeType.RECTANGLE;
                        if (activeShapeType !== null && activeShapeType !== ShapeType.SKELETON &&
                            taskAllowsShape(taskContext, activeShapeType)) nextShapeType = activeShapeType;
                    }
                    dispatch(rememberObject({
                        activeLabelID: labelID,
                        activeObjectType: nextObjectType,
                        activeShapeType: nextShapeType,
                    }, false));
                }

                message.destroy();
                message.success(formatMessage('Default label has been changed to "{0}"', [String(label.name)]));
            }
        }
    };

    const handlers: Record<keyof typeof componentShortcuts, (event: KeyboardEvent, shortcut: string) => void> = {};

    for (const index of [1, 2, 3, 4, 5, 6, 7, 8, 9, 0]) {
        handlers[makeKey(index)] = (event: KeyboardEvent) => {
            handleHelper(event, index);
        };
    }

    return (
        <div className='cvat-objects-sidebar-labels-list'>
            <GlobalHotKeys keyMap={subKeyMap(componentShortcuts, keyMap)} handlers={handlers} />
            <div className='cvat-objects-sidebar-labels-list-header'>
                <Text>{formatMessage('Items: {0}', [String(labels.length)])}</Text>
            </div>
            {labelIDs.map(
                (labelID: number): JSX.Element => (
                    <LabelItemContainer key={labelID} labelID={labelID} />
                ),
            )}
        </div>
    );
}

export default React.memo(LabelsListComponent);
