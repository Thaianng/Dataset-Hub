"""Verify visible text semantics and bounded projection against real PostgreSQL."""

import os
from threading import Event
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from storage_api.database import DatabaseConnector
from storage_api.label_search import SEARCH_SQL, build_search_batch, literal_pattern, normalized_text, search_objects, link_search_batch


def test_search_preserves_phrase_and_category_while_removing_table_markup() -> None:
    result = search_objects({'annotations': [
        {'category_name': 'TITLE', 'text': '<table><tr><td>Giấy</td><td>xuất <b>kho</b></td></tr></table><script>secret</script>'},
        {'category_name': 'header'},
    ]})
    assert result == [('title', 'giấy xuất kho'), ('header', '')]
    assert normalized_text('  GIẤY   XUẤT KHO  ') == 'giấy xuất kho'
    assert literal_pattern('10%_\\') == '%10\\%\\_\\\\%'


def test_unsupported_annotation_is_explicit_instead_of_empty_search() -> None:
    with pytest.raises(ValueError, match='annotations array'):
        search_objects({'text': 'unsupported'})


@pytest.mark.skipif(not os.environ.get('LABEL_SEARCH_TEST_DATABASE_URL'), reason='Requires isolated PostgreSQL')
def test_search_projection_batches_scopes_pagination_and_failure() -> None:
    database = DatabaseConnector(os.environ['LABEL_SEARCH_TEST_DATABASE_URL'], 1, 3)
    database.open()
    dataset_id, user_id = uuid4(), uuid4()
    artifact, bad_artifact = str(uuid4()), str(uuid4())
    index, other_index = str(uuid4()), str(uuid4())
    try:
        with database.comparison_connection() as connection:
            connection.execute('INSERT INTO users(user_id,display_name) VALUES(%s,%s)', (user_id, str(user_id)))
            connection.execute('INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,%s)',
                (dataset_id,user_id,str(dataset_id),'Search integration'))
            for key in (index, other_index):
                connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,state) VALUES(%s,%s,'version','ready')", (key,dataset_id))
            connection.execute("INSERT INTO comparison_artifacts(artifact_key,annotation_set_id,state) VALUES(%s,%s,'ready')", (artifact,uuid4()))
            connection.execute('INSERT INTO annotation_search_jobs(artifact_key) VALUES(%s)', (artifact,))
            for number in range(101):
                reference = f'{number:04}.png'
                connection.execute('INSERT INTO comparison_label_rows VALUES(%s,%s,%s,%s,%s)',
                    (artifact,reference,[],3,Jsonb({'annotations': [
                        {'category_name':'header','text':'Giấy xuất kho'},
                        {'category_name':'header','text':'Giấy xuất kho'},
                        {'category_name':'title','text':'10%_ done' if number==0 else 'hóa đơn'},
                    ]})))
                connection.execute("INSERT INTO comparison_members VALUES(%s,%s,%s,%s,%s,'train',3,%s,%s)",
                    (index,uuid4(),bytes(32),bytes(32),bytes(32),Jsonb({'number':number}),Jsonb([{'artifact':artifact,'reference':reference}])))
        with database.comparison_connection() as connection:
            connection.execute("UPDATE comparison_indexes SET search_requested=true WHERE index_key=%s", (index,))
        link_search_batch(database)
        stopped = Event()
        build_search_batch(database, stopped)
        with database.comparison_connection() as connection:
            assert connection.execute('SELECT state,processed FROM annotation_search_jobs WHERE artifact_key=%s',(artifact,)).fetchone()==('queued',100)
        stopped.set()
        with pytest.raises(InterruptedError):
            build_search_batch(database, stopped)
        stopped.clear()
        build_search_batch(database, stopped)
        build_search_batch(database, stopped)
        with database.comparison_connection() as connection:
            assert connection.execute('SELECT state,processed FROM annotation_search_jobs WHERE artifact_key=%s',(artifact,)).fetchone()==('ready',101)
            assert connection.execute('SELECT count(*) FROM annotation_search_rows WHERE artifact_key=%s',(artifact,)).fetchone()[0]==303
            first = connection.execute(SEARCH_SQL,(index,None,None,'header','header','','%%',10,index)).fetchall()
            second = connection.execute(SEARCH_SQL,(index,first[-1][0],first[-1][0],'header','header','','%%',100,index)).fetchall()
            assert len(first)==10 and len(second)==91
            assert len({row[0] for row in first+second})==101
            assert not connection.execute(SEARCH_SQL,(index,None,None,'title','title','giấy xuất kho','%giấy xuất kho%',10,index)).fetchall()
            assert not connection.execute(SEARCH_SQL,(other_index,None,None,'header','header','','%%',10,other_index)).fetchall()
            assert len(connection.execute(SEARCH_SQL,(index,None,None,'title','title','10%_',literal_pattern('10%_'),10,index)).fetchall())==1
            connection.execute("INSERT INTO comparison_artifacts(artifact_key,annotation_set_id,state) VALUES(%s,%s,'ready')", (bad_artifact,uuid4()))
            connection.execute('INSERT INTO comparison_label_rows VALUES(%s,%s,%s,%s,%s)',(bad_artifact,'bad.png',[],1,Jsonb({'wrong':True})))
            connection.execute('INSERT INTO annotation_search_jobs(artifact_key) VALUES(%s)',(bad_artifact,))
        build_search_batch(database,stopped)
        with database.comparison_connection() as connection:
            state,error = connection.execute('SELECT state,error FROM annotation_search_jobs WHERE artifact_key=%s',(bad_artifact,)).fetchone()
            assert state=='failed' and 'annotations array' in error
            assert connection.execute('SELECT state FROM comparison_artifacts WHERE artifact_key=%s',(bad_artifact,)).fetchone()[0]=='ready'
    finally:
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM comparison_artifacts WHERE artifact_key=ANY(%s)',([artifact,bad_artifact],))
            connection.execute('DELETE FROM datasets WHERE dataset_id=%s',(dataset_id,))
            connection.execute('DELETE FROM users WHERE user_id=%s',(user_id,))
        database.close()
