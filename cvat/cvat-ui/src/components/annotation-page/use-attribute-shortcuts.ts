import { KeyboardEventHandler } from 'react';
import { useDispatch, useStore } from 'react-redux';
import { redoActionAsync, saveAnnotationsAsync, undoActionAsync } from 'actions/annotation-actions';
import { CombinedState } from 'reducers';
import isAbleToChangeFrame from 'utils/is-able-to-change-frame';

export default function useAttributeShortcuts(): KeyboardEventHandler<HTMLElement> {
    const dispatch = useDispatch();
    const store = useStore<CombinedState>();

    return (event): void => {
        if (!(event.target instanceof Node) || !event.currentTarget.contains(event.target) ||
            event.nativeEvent.isComposing || !(event.ctrlKey || event.metaKey) || event.altKey) return;
        const key = event.key.toLowerCase();
        if (key !== 'z' && key !== 'y' && key !== 's') return;

        // Committed attributes must use CVAT history, not the browser's separate text undo stack.
        event.preventDefault();
        event.stopPropagation();
        const { annotation } = store.getState();
        if (key === 's') {
            if (!annotation.annotations.saving.uploading && !annotation.historyPreview) {
                dispatch(saveAnnotationsAsync());
            }
            return;
        }
        if (!isAbleToChangeFrame()) return;
        const { history } = annotation.annotations;
        if (key === 'y' || event.shiftKey) {
            if (history.redo.length) dispatch(redoActionAsync());
        } else if (history.undo.length) dispatch(undoActionAsync());
    };
}
