import { translate } from 'i18n';
import React from 'react';
import Select from 'antd/lib/select';
import { handleDropdownKeyDown } from 'utils/dropdown-utils';

export interface MemberRoleSelectorProps {
    value: string | null;
    onChange: (role: string) => void;
    disabled?: boolean;
}

const roleOptions = [
    { value: 'worker', label: translate('Worker') },
    { value: 'supervisor', label: translate('Supervisor') },
    { value: 'maintainer', label: translate('Maintainer') },
    { value: 'owner', label: translate('Owner') },
];

export default function MemberRoleSelector(props: Readonly<MemberRoleSelectorProps>): JSX.Element {
    const { value, onChange, disabled } = props;

    return (
        <Select
            value={value}
            onChange={onChange}
            disabled={disabled || value === 'owner'}
            onKeyDown={handleDropdownKeyDown}
            className='cvat-organization-member-role-selector'
            placeholder={translate('Select role')}
        >
            {value === 'owner' ? (
                <Select.Option value='owner'>{translate('Owner')}</Select.Option>
            ) : (
                roleOptions.filter((option) => option.value !== 'owner').map((option) => (
                    <Select.Option key={option.value} value={option.value}>{option.label}</Select.Option>
                ))
            )}
        </Select>
    );
}
