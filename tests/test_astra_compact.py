import sqlite3
import pytest

from scripts.astra_compact import plan


def test_compaction_reserves_full_copy_and_wal(tmp_path):
    with sqlite3.connect(tmp_path/'app.db') as db:
        db.execute('create table records(value blob)')
        db.execute('insert into records values(zeroblob(1000000))')
        db.commit()
        db.execute('delete from records')
        db.commit()
        report=plan(db,100<<30)
        assert report['reusable']>900000
        with pytest.raises(RuntimeError):
            plan(db,report['allocated']*2+(10<<30)-1)
        db.execute('vacuum')
        assert plan(db,100<<30)['allocated']<report['allocated']
