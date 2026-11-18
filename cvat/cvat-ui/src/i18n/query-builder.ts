import { AntdConfig as baseConfig, Config } from '@react-awesome-query-builder/antd';
import { Message, translate } from './index';

const labels: ReadonlyMap<string, Message> = new Map<string, Message>([
    [
        'Value',
        'Value',
    ],
    [
        'Field',
        'Field',
    ],
    [
        'Function',
        'Function',
    ],
    [
        'Operator',
        'Operator',
    ],
    [
        'Select field',
        'Select field',
    ],
    [
        'Select function',
        'Select function',
    ],
    [
        'Select operator',
        'Select operator',
    ],
    [
        'Lock',
        'Lock',
    ],
    [
        'Locked',
        'Locked',
    ],
    [
        'Add group',
        'Add group',
    ],
    [
        'Add condition',
        'Add condition',
    ],
    [
        'Add default condition',
        'Add default condition',
    ],
    [
        'Default:',
        'Default:',
    ],
    [
        'Add rule',
        'Add rule',
    ],
    [
        'Add sub rule',
        'Add sub rule',
    ],
    [
        'Not',
        'Not',
    ],
    [
        'And',
        'And',
    ],
    [
        'Or',
        'Or',
    ],
    [
        'Select source',
        'Select source',
    ],
    [
        'Select value source',
        'Select value source',
    ],
    [
        'Contains',
        'Contains',
    ],
    [
        'Not contains',
        'Not contains',
    ],
    [
        'Starts with',
        'Starts with',
    ],
    [
        'Ends with',
        'Ends with',
    ],
    [
        'Between',
        'Between',
    ],
    [
        'Not between',
        'Not between',
    ],
    [
        'Is empty',
        'Is empty',
    ],
    [
        'Is not empty',
        'Is not empty',
    ],
    [
        'Is null',
        'Is null',
    ],
    [
        'Is not null',
        'Is not null',
    ],
    [
        'Any in',
        'Any in',
    ],
    [
        'Not in',
        'Not in',
    ],
    [
        'Equals',
        'Equals',
    ],
    [
        'Not equals',
        'Not equals',
    ],
    [
        'Proximity search',
        'Proximity search',
    ],
    [
        'Some',
        'Some',
    ],
    [
        'All',
        'All',
    ],
    [
        'None',
        'None',
    ],
    [
        'Count ==',
        'Count ==',
    ],
    [
        'Count !=',
        'Count !=',
    ],
    [
        'Count <',
        'Count <',
    ],
    [
        'Count <=',
        'Count <=',
    ],
    [
        'Count >',
        'Count >',
    ],
    [
        'Count >=',
        'Count >=',
    ],
    [
        'Count between',
        'Count between',
    ],
    [
        'Count not between',
        'Count not between',
    ],
]);

function translateFilterLabel(label: string): string {
    if (!/[a-z]/i.test(label)) return label;
    const message = labels.get(label);
    if (!message) throw new Error(`Missing filter interface translation for "${label}".`);
    return translate(message);
}

export const AntdConfig: Config = {
    ...baseConfig,
    conjunctions: Object.fromEntries(Object.entries(baseConfig.conjunctions).map(([key, value]) => (
        [key, { ...value, label: translateFilterLabel(value.label) }]
    ))),
    operators: Object.fromEntries(Object.entries(baseConfig.operators).map(([key, value]) => (
        [key, { ...value, label: translateFilterLabel(value.label) }]
    ))),
    settings: {
        ...baseConfig.settings,
        valueLabel: translate('Value'),
        valuePlaceholder: translate('Value'),
        fieldLabel: translate('Field'),
        operatorLabel: translate('Operator'),
        funcLabel: translate('Function'),
        fieldPlaceholder: translate('Select field'),
        funcPlaceholder: translate('Select function'),
        operatorPlaceholder: translate('Select operator'),
        lockLabel: translate('Lock'),
        lockedLabel: translate('Locked'),
        deleteLabel: translate('Delete'),
        addGroupLabel: translate('Add group'),
        addCaseLabel: translate('Add condition'),
        addDefaultCaseLabel: translate('Add default condition'),
        defaultCaseLabel: translate('Default:'),
        addRuleLabel: translate('Add rule'),
        addSubRuleLabel: translate('Add sub rule'),
        delGroupLabel: translate('Delete'),
        notLabel: translate('Not'),
        fieldSourcesPopupTitle: translate('Select source'),
        valueSourcesPopupTitle: translate('Select value source'),
    },
};
