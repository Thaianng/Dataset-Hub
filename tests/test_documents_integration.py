"""Exercise document grouping, pagination and access control against the live API."""

import hashlib
import json
import os
import secrets
import subprocess
from uuid import uuid4

import pytest
import requests


@pytest.mark.skipif(not os.environ.get('DOCUMENTS_INTEGRATION_URL'), reason='Requires development Docker database and API')
def test_documents_keep_page_identity_and_order_across_pagination() -> None:
    base = os.environ['DOCUMENTS_INTEGRATION_URL']
    user_id, dataset_id = str(uuid4()), str(uuid4())
    token = 'dh_' + secrets.token_urlsafe(32)
    headers = {'X-API-Key': token}

    def sql(statement: str) -> str:
        result = subprocess.run(['docker', 'exec', 'dataset-hub-postgres-1', 'psql', '-U', 'dataset_hub',
            '-d', 'dataset_hub_storage', '-v', 'ON_ERROR_STOP=1', '-Atc', statement],
            check=False, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        return result.stdout

    sql(f"INSERT INTO users(user_id,display_name,api_key_hash,is_admin) VALUES('{user_id}','documents-{user_id}',decode('{hashlib.sha256(token.encode()).hexdigest()}','hex'),false)")
    try:
        sql(f"INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES('{dataset_id}','documents-{dataset_id}','Documents test','{user_id}')")
        for index in range(32):
            for page_index in (10, 2):
                metadata = json.dumps({'custom_source': {'document_id': f'batch/doc-{index:02}',
                    'sample_path': 'batch', 'page_index': page_index, 'page_count': 11}})
                sql(f"""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,landing_key,batch_id,attrs,ingest_date)
                    SELECT '{uuid4()}',i.content_sha256,'{dataset_id}','test','doc-{index}-page-{page_index}.png',
                    '{uuid4()}','documents-test','{metadata}'::jsonb,current_date FROM images i JOIN blobs b USING(content_sha256)
                    WHERE b.status='active' LIMIT 1""")
        url = f'{base}/v1/datasets/{dataset_id}'
        assert requests.get(url+'/documents', timeout=30).status_code == 401
        response = requests.get(url+'/documents', headers=headers, timeout=30)
        assert response.status_code == 200, response.text
        first = response.json()
        assert len(first['items']) == 30
        assert first['items'][0]['page_count'] == 2
        second = requests.get(url+'/documents', headers=headers, params={'cursor':first['next_cursor']}, timeout=30).json()
        assert len(second['items']) == 2 and second['next_cursor'] is None
        pages = requests.get(url+'/document-pages', headers=headers, params={'document_id':'batch/doc-00','limit':1}, timeout=30).json()
        assert pages['items'][0]['attrs']['custom_source']['page_index'] == 2
        following = requests.get(url+'/document-pages', headers=headers, params={'document_id':'batch/doc-00','limit':1,'offset':pages['next_offset']}, timeout=30).json()
        assert following['items'][0]['attrs']['custom_source']['page_index'] == 10
        assert pages['items'][0]['content_sha256'] == following['items'][0]['content_sha256']
        assert pages['items'][0]['alias_id'] != following['items'][0]['alias_id']
        other = requests.get(f'{base}/v1/datasets/{uuid4()}/documents', headers=headers, timeout=30)
        assert other.status_code in (403,404)
    finally:
        sql(f"DELETE FROM image_aliases WHERE dataset_id='{dataset_id}'; DELETE FROM datasets WHERE dataset_id='{dataset_id}'; DELETE FROM users WHERE user_id='{user_id}'")
