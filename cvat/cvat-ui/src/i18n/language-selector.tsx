import React from 'react';
import Select from 'antd/lib/select';
import Modal from 'antd/lib/modal';
import { translate } from './index';
import { language, LANGUAGE_QUERY_PARAMETER, Language } from './language';

export default function LanguageSelector(): JSX.Element {
    const changeLanguage = (selected: Language): void => {
        if (selected === language) return;
        const destination = new URL(window.location.href);
        destination.searchParams.set(LANGUAGE_QUERY_PARAMETER, selected);
        Modal.confirm({
            title: translate('Change interface language?'),
            content: translate('The page will reload. Save any unfinished work before switching languages.'),
            okText: translate('Continue'),
            cancelText: translate('Cancel'),
            okButtonProps: { 'data-testid': 'interface-language-confirm' },
            cancelButtonProps: { 'data-testid': 'interface-language-cancel' },
            onOk: () => window.location.assign(destination.toString()),
        });
    };

    return (
        <Select<Language>
            aria-label={translate('Interface language')}
            data-testid='interface-language'
            value={language}
            onChange={changeLanguage}
            popupMatchSelectWidth={false}
            options={[
                { value: 'vi', label: <span data-testid='interface-language-vi'>Tiếng Việt</span> },
                { value: 'en', label: <span data-testid='interface-language-en'>English</span> },
            ]}
        />
    );
}
