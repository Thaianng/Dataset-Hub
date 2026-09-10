"""Exercise SQL validation and real scoped SQL execution without source mutation."""

import os
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb
from storage_api.database import DatabaseConnector
from storage_api.routers.data_studio import undefined_column_message
from storage_api.studio_sql import SCOPED_DATA, compile_query


@pytest.mark.parametrize('query', [
    'DELETE FROM data', 'SELECT * FROM users', 'SELECT * FROM pg_catalog.pg_authid',
    "SELECT pg_read_file('/etc/passwd')", "SELECT * FROM read_parquet('https://example.com/a.parquet')",
    'SELECT pg_sleep(30)', 'SELECT 1; SELECT 2', 'COPY data TO \'/tmp/export\'',
    'SELECT * INTO new_table FROM data', 'SELECT * FROM data FOR UPDATE',
    'WITH x AS (DELETE FROM users RETURNING *) SELECT * FROM x',
    'WITH RECURSIVE x AS (SELECT * FROM data UNION ALL SELECT * FROM x) SELECT * FROM x',
    'SELECT * FROM users WHERE EXISTS (WITH users AS (SELECT * FROM data) SELECT * FROM users)',
    "SELECT set_config('statement_timeout','0',false)", 'SELECT current_user',
    "SELECT 'users'::regclass", 'SELECT * FROM public.data', 'SELECT * FROM "DATA"',
])
def test_studio_rejects_external_or_mutating_sql(query: str) -> None:
    with pytest.raises(ValueError):
        compile_query(query)


@pytest.mark.parametrize('query', [
    "SELECT DISTINCT image, file_name FROM data WHERE category='header' LIMIT 10",
    "SELECT * FROM train WHERE text ILIKE '%giấy xuất kho%'",
    'SELECT category, COUNT(*) AS count FROM data GROUP BY category ORDER BY count DESC',
    'WITH x AS (SELECT * FROM data) SELECT * FROM x',
    'SELECT * FROM DATA LIMIT 10',
])
def test_studio_accepts_common_duckdb_queries(query: str) -> None:
    assert compile_query(query)


def test_studio_explains_label_value_used_as_column() -> None:
    message = undefined_column_message('column "paragraph" does not exist')
    assert 'WHERE category = \'paragraph\'' in message
    assert 'image, file_name, path, split, width, height, category, text' in message


@pytest.mark.skipif(not os.environ.get('LABEL_SEARCH_TEST_DATABASE_URL'), reason='Requires isolated PostgreSQL')
def test_studio_queries_preserve_dataset_version_scope_and_aggregations() -> None:
    database = DatabaseConnector(os.environ['LABEL_SEARCH_TEST_DATABASE_URL'], 1, 3)
    database.open()
    dataset, owner, artifact = uuid4(), uuid4(), str(uuid4())
    first, second = str(uuid4()), str(uuid4())
    try:
        with database.comparison_connection() as connection:
            connection.execute('INSERT INTO users(user_id,display_name) VALUES(%s,%s)',(owner,str(owner)))
            connection.execute('INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,%s)',(dataset,owner,str(dataset),'Studio test'))
            connection.execute("INSERT INTO comparison_artifacts(artifact_key,annotation_set_id,state) VALUES(%s,%s,'ready')",(artifact,uuid4()))
            for version in (first,second):
                connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,state) VALUES(%s,%s,'version','ready')",(version,dataset))
                for number in range(3):
                    asset, reference = uuid4(), f'{version}-{number}'
                    connection.execute('INSERT INTO comparison_label_rows VALUES(%s,%s,%s,%s,%s)',(artifact,reference,[],1,Jsonb({})))
                    connection.execute('INSERT INTO annotation_search_rows VALUES(%s,%s,0,%s,%s)',(artifact,reference,'title','giấy xuất kho' if version==first else 'hóa đơn'))
                    connection.execute("INSERT INTO comparison_members VALUES(%s,%s,%s,%s,%s,'train',1,%s,%s)",
                        (version,asset,bytes(32),bytes(32),bytes(32),Jsonb({'original_name':f'{number}.png','width':10,'height':20}),Jsonb([])))
                    connection.execute('INSERT INTO annotation_search_members VALUES(%s,%s,%s,%s)',(version,asset,artifact,reference))
        sql = compile_query("SELECT file_name FROM train WHERE category='title' AND text ILIKE '%giấy xuất kho%' ORDER BY file_name")
        with database.comparison_connection() as connection:
            connection.execute('SET TRANSACTION READ ONLY')
            with connection.cursor(name='studio_test') as cursor:
                cursor.execute(SCOPED_DATA + 'SELECT * FROM ('+sql.replace('%','%%')+') result LIMIT 101',(first,))
                assert cursor.fetchall()==[('0.png',),('1.png',),('2.png',)]
                assert cursor.description[0].name=='file_name'
            assert connection.execute(SCOPED_DATA+sql.replace('%','%%'),(second,)).fetchall()==[]
            count = compile_query('WITH x AS (SELECT * FROM data) SELECT category, COUNT(*) FROM x GROUP BY category')
            assert connection.execute(SCOPED_DATA+'SELECT * FROM ('+count+') result LIMIT 101',(second,)).fetchall()==[('title',3)]
    finally:
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM datasets WHERE dataset_id=%s',(dataset,))
            connection.execute('DELETE FROM comparison_artifacts WHERE artifact_key=%s',(artifact,))
            connection.execute('DELETE FROM users WHERE user_id=%s',(owner,))
        database.close()
