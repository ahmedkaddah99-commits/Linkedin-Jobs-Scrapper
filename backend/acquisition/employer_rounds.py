"""Durable full-list collection rounds; source absence never closes vacancies."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def initialize(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS employer_collection_rounds(
        round_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL,
        finished_at TEXT, employers_total INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS employer_collection_round_members(
        round_id INTEGER NOT NULL, source_key TEXT NOT NULL, source_json TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending', started_at TEXT, finished_at TEXT,
        usable_jobs INTEGER NOT NULL DEFAULT 0, focus_jobs INTEGER NOT NULL DEFAULT 0,
        outcome TEXT NOT NULL DEFAULT '', duration_seconds REAL NOT NULL DEFAULT 0,
        PRIMARY KEY(round_id,source_key));
      CREATE TABLE IF NOT EXISTS employer_outbox(
        round_id INTEGER NOT NULL, source_key TEXT NOT NULL, observed_at TEXT NOT NULL,
        payload BLOB NOT NULL, usable INTEGER NOT NULL, focused INTEGER NOT NULL,
        outcome TEXT NOT NULL, duration REAL NOT NULL, PRIMARY KEY(round_id,source_key));
      CREATE TABLE IF NOT EXISTS employer_collection_totals(
        id INTEGER PRIMARY KEY CHECK(id=1), rounds_completed INTEGER NOT NULL DEFAULT 0);
      INSERT OR IGNORE INTO employer_collection_totals(id) VALUES(1);
    ''')

    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'claim' not in {r[1] for r in db.execute('PRAGMA table_info(employer_collection_round_members)')}:
            db.execute("ALTER TABLE employer_collection_round_members ADD COLUMN claim TEXT NOT NULL DEFAULT ''")


def next_batch(db, limit):
    """Caller holds the existing exclusive collector lock across the batch."""
    initialize(db)
    if not 1 <= limit <= 20:
        raise ValueError('batch must contain 1..20 employers')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM employer_outbox LIMIT 1').fetchone():
            raise RuntimeError('pending_import_requires_replay')
        cutoff=(datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
        old=[r[0] for r in db.execute('''SELECT round_id FROM employer_collection_rounds
            WHERE finished_at<? AND round_id NOT IN
            (SELECT round_id FROM employer_collection_rounds ORDER BY round_id DESC LIMIT 2)''',(cutoff,))]
        if old:
            db.executemany('DELETE FROM employer_collection_round_members WHERE round_id=?',[(r,) for r in old])
            db.executemany('DELETE FROM employer_collection_rounds WHERE round_id=?',[(r,) for r in old])
            db.execute('UPDATE employer_collection_totals SET rounds_completed=rounds_completed+? WHERE id=1',(len(old),))
        active = db.execute('SELECT round_id FROM employer_collection_rounds WHERE finished_at IS NULL ORDER BY round_id LIMIT 1').fetchone()
        if active:
            round_id = active[0]
        else:
            sources = db.execute('SELECT * FROM priority_employers WHERE enabled=1 ORDER BY source_key').fetchall()
            if not sources:
                return None, []
            round_id = db.execute('INSERT INTO employer_collection_rounds(started_at,employers_total) VALUES(?,?)', (now(),len(sources))).lastrowid
            # Rotate who starts first under the shared request ceiling. Snapshot
            # insertion order fixes this priority across restarts of this round.
            start = (round_id - 1) % len(sources)
            sources = sources[start:] + sources[:start]
            db.executemany('INSERT INTO employer_collection_round_members(round_id,source_key,source_json) VALUES(?,?,?)',
                           [(round_id,s['source_key'],json.dumps(dict(s))) for s in sources])
        # The flock proves all earlier running claims were interrupted.
        # Reserve one slot for the oldest interruption without starving untried
        # employers. A single-slot run finishes untried members first.
        def select(state, size):
            return db.execute("""SELECT source_key,source_json FROM employer_collection_round_members
                WHERE round_id=? AND state=? ORDER BY started_at,
                CASE WHEN state='pending' THEN rowid END, source_key LIMIT ?""",
                (round_id,state,size)).fetchall()

        interrupted = select('running',limit)
        reserved = int(limit>1 and bool(interrupted))
        pending = select('pending',limit-reserved)
        members = interrupted[:limit-len(pending)] + pending
        db.executemany("UPDATE employer_collection_round_members SET state='running',started_at=?,claim=? WHERE round_id=? AND source_key=?", [(now(),uuid4().hex,round_id,m[0]) for m in members])
        claims = []
        for m in members:
            claim, started = db.execute(
                "SELECT claim,started_at FROM employer_collection_round_members WHERE round_id=? AND source_key=?",
                (round_id,m[0])).fetchone()
            claims.append(dict(json.loads(m[1]), claim=claim, claim_started=started))
    return round_id, claims


def finish_member(db, round_id, source_key, *, claim, usable=0, focused=0, outcome='', seconds=0, failed=False):
    with db:
        changed = db.execute('''UPDATE employer_collection_round_members SET state=?,finished_at=?,
          usable_jobs=?,focus_jobs=?,outcome=?,duration_seconds=? WHERE round_id=? AND source_key=? AND state='running' AND claim=?''',
          ('failed' if failed else 'completed',now(),usable,focused,outcome,seconds,round_id,source_key,claim))
        if not changed.rowcount:
            raise RuntimeError("stale_employer_claim")
        pending = db.execute("SELECT count(*) FROM employer_collection_round_members WHERE round_id=? AND state IN ('pending','running','delivering')", (round_id,)).fetchone()[0]
        if not pending:
            db.execute('UPDATE employer_collection_rounds SET finished_at=? WHERE round_id=? AND finished_at IS NULL',(now(),round_id))


def summary(db):
    initialize(db)
    row = db.execute('SELECT * FROM employer_collection_rounds ORDER BY round_id DESC LIMIT 1').fetchone()
    if not row:
        return {'rounds_completed':0}
    result = dict(row)
    result['rounds_completed'] = db.execute('SELECT count(*) FROM employer_collection_rounds WHERE finished_at IS NOT NULL').fetchone()[0]+db.execute('SELECT rounds_completed FROM employer_collection_totals WHERE id=1').fetchone()[0]
    result['states'] = dict(db.execute('SELECT state,count(*) FROM employer_collection_round_members WHERE round_id=? GROUP BY state',(row['round_id'],)))
    result['usable_jobs'],result['focus_jobs'] = db.execute('SELECT COALESCE(sum(usable_jobs),0),COALESCE(sum(focus_jobs),0) FROM employer_collection_round_members WHERE round_id=?',(row['round_id'],)).fetchone()
    result['duration_seconds'] = (datetime.fromisoformat(row['finished_at'] or now())-datetime.fromisoformat(row['started_at'])).total_seconds()
    return result

MAX_DELIVERY_BYTES = 16 * 1024 * 1024


def stage_import(db, round_id, source, payload, *, usable, focused, outcome, duration):
    """The exclusive collector flock also guards recovery of this single pending batch."""
    if len(payload) > MAX_DELIVERY_BYTES or focused > 10000:
        raise ValueError('focus_batch_exceeds_delivery_budget')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM employer_outbox LIMIT 1').fetchone():
            raise RuntimeError('pending_import_requires_replay')
        changed = db.execute("""UPDATE employer_collection_round_members SET state='delivering'
            WHERE round_id=? AND source_key=? AND state='running' AND claim=?""",
            (round_id,source['source_key'],source['claim']))
        if not changed.rowcount:
            raise RuntimeError('stale_employer_claim')
        db.execute('INSERT INTO employer_outbox VALUES (?,?,?,?,?,?,?,?)',
            (round_id, source['source_key'], source['claim_started'], payload, usable, focused, outcome, duration))


def drain_import(db, deliver):
    """Retry the same logical event after a crash. Never ack an uncommitted import."""
    initialize(db)
    item = db.execute("""SELECT o.*,m.claim FROM employer_outbox o
        JOIN employer_collection_round_members m USING(round_id,source_key)
        WHERE m.state='delivering' LIMIT 1""").fetchone()
    if not item:
        return
    if datetime.now(timezone.utc) - datetime.fromisoformat(item['observed_at']) > timedelta(hours=1):
        print(json.dumps({'event':'overdue_import','bytes':len(item['payload'])}),flush=True)
    deliver(item['payload'], item['observed_at'])
    with db:
        key = (item['round_id'], item['source_key'])
        changed = db.execute("""UPDATE employer_collection_round_members SET state='running'
            WHERE round_id=? AND source_key=? AND state='delivering' AND claim=?""", (*key,item['claim']))
        if not changed.rowcount:
            raise RuntimeError('stale_employer_claim')
        db.execute('DELETE FROM employer_outbox WHERE round_id=? AND source_key=?',key)
        # Only the final chunk settles the employer. If interrupted in between,
        # the next lock owner reclaims the running source and polls it again.
        if item['outcome'] == '_more_chunks':
            return
        finish_member(db,*key,claim=item['claim'],usable=item['usable'],focused=item['focused'],
                      outcome=item['outcome'],seconds=item['duration'],failed=item['outcome']=='delivery_limit')
