"""Continuously enrich queued published versions with Mistral Nemo on the VPS."""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import signal
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from backend.application.catalog_enrichment import EnrichmentStageError, attach_source_metadata, enrich_version
from backend.application.enrichment_field_pass import missing_fields, supplement
from backend.application.catalog_job_filters import PROMPT_VERSION as FILTER_PROMPT
from backend.application.vps_job_descriptions import NEMO_MODEL, SECTIONS
from backend.config import load_project_dotenv
from backend.database.connection import database_session, validate_release_provenance
from backend.acquisition.job_lifecycle import exclusion_reason

# AI requests remain concurrent; bound the separate remote persistence lane.
DATABASE_SLOTS = threading.BoundedSemaphore(4)
FOCUS_ONLY = False


def queue_scope_sql() -> str:
    if FOCUS_ONLY:
        return """EXISTS(SELECT 1 FROM job_posting_versions fv WHERE fv.version_id=q.version_id
            AND json_valid(fv.payload_json)
            AND json_extract(fv.payload_json,'$.employer_focus.scope_version')='verified_employers_germany_business_v1')"""
    return """EXISTS(SELECT 1 FROM acquisition_publication_jobs pj
            WHERE pj.publication_id=(SELECT publication_id FROM acquisition_publication_head WHERE head_id=1)
            AND pj.canonical_job_id=q.canonical_job_id)"""


FILTER_ACCEPTABLE_SQL = """CASE WHEN json_valid(f.filters_json) THEN
    json_type(f.filters_json)='object' AND (
        json_extract(f.filters_json,'$.collar')='blue'
        OR EXISTS(SELECT 1 FROM job_filter_roles r WHERE r.version_id=f.version_id
            AND r.content_hash=f.content_hash)) ELSE 0 END"""


DESCRIPTION_ACCEPTABLE_SQL = """d.prompt_version IN ('runr_description_v1','runr_description_nemo_v2','runr_description_nemo_v3','runr_description_nemo_v4')
    AND CASE WHEN json_valid(d.summary_json) AND json_valid(d.structured_json) THEN
        json_type(d.summary_json)='object' AND json_type(d.structured_json)='object' AND (
            COALESCE(json_array_length(d.summary_json,'$.responsibilities'),0)>0
            OR COALESCE(json_array_length(d.summary_json,'$.required_qualifications'),0)>0
            OR COALESCE(json_array_length(d.summary_json,'$.preferred_qualifications'),0)>0
            OR COALESCE(json_array_length(d.summary_json,'$.benefits'),0)>0
            OR COALESCE(json_array_length(d.summary_json,'$.application_details'),0)>0
            OR (d.provider NOT IN ('rules','runr_rules')
                AND LENGTH(TRIM(COALESCE(json_extract(d.summary_json,'$.overview'),'')))>0))
        AND COALESCE(json_extract(d.summary_json,'$.output_language'),'en') IN ('en','und')
        ELSE 0 END"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def execute(sql: str, args=()) -> list[dict]:
    if os.environ.get('DATABASE_BACKEND', 'sqlite') == 'sqlite' and not os.environ.get('TURSO_DATABASE_URL'):
        # Each claim is a single UPDATE ... RETURNING transaction. Separate
        # connections avoid sharing SQLite cursors between concurrent AI jobs.
        with DATABASE_SLOTS, database_session(PROJECT / 'data' / 'backend.sqlite3') as connection:
            return [dict(row) for row in connection.execute(sql, args).fetchall()]
    def parameter(value):
        if value is None:
            return {"type": "null"}
        if isinstance(value, int):
            return {"type": "integer", "value": str(value)}
        return {"type": "text", "value": str(value)}
    body = {"requests": [{"type": "execute", "stmt": {
        "sql": sql, "args": [parameter(v) for v in args], "want_rows": True}}, {"type": "close"}]}
    url = os.environ["TURSO_DATABASE_URL"].replace("libsql://", "https://").rstrip("/") + "/v2/pipeline"
    request = Request(url, data=json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + os.environ["TURSO_AUTH_TOKEN"], "Content-Type": "application/json"})
    started = time.monotonic()
    acquired = started
    try:
        with DATABASE_SLOTS:
            acquired = time.monotonic()
            with urlopen(request, timeout=30) as response:
                result = json.load(response)["results"][0]
    finally:
        elapsed = time.monotonic() - started
        if elapsed >= 2:
            print(json.dumps({"event": "enrichment_database_slow", "operation": sql.split()[0],
                              "seconds": round(elapsed, 3),
                              "slot_wait_seconds": round(acquired - started, 3)}), flush=True)
    if result["type"] != "ok":
        raise RuntimeError("turso_" + str(result.get("error", {}).get("code", "unknown")))
    value = result["response"]["result"]
    def decode(cell):
        if cell["type"] == "null":
            return None
        if cell["type"] == "integer":
            return int(cell["value"])
        return cell["value"]
    names = [c["name"] for c in value["cols"]]
    return [dict(zip(names, map(decode, row))) for row in value["rows"]]


def credits_available():
    request=Request("https://openrouter.ai/api/v1/credits",headers={
        "Authorization":"Bearer "+os.environ["OPENROUTER_API_KEY"]})
    with urlopen(request,timeout=10) as response:
        data=json.load(response)["data"]
    if not float(data["total_credits"])>float(data["total_usage"]):
        return False
    request=Request("https://openrouter.ai/api/v1/key",headers={
        "Authorization":"Bearer "+os.environ["OPENROUTER_API_KEY"]})
    with urlopen(request,timeout=10) as response:
        key=json.load(response)["data"]
    if key.get("limit_reset") != "monthly" or not 0 < float(key["limit"]) <= 5:
        raise ValueError("monthly provider ceiling missing")
    return float(key["limit_remaining"]) > 0


class NemoClient:
    """Bound monthly cost before calls and retain a durable local usage ledger."""
    def __init__(self, ledger: Path, budget: float):
        self.lock = threading.Lock()
        self.local = threading.local()
        self.payment_required = threading.Event()
        if not math.isfinite(budget) or budget <= 0:
            raise ValueError('invalid monthly budget')
        self.budget = min(budget, 5.0)
        ledger.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(ledger, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY,day TEXT,reserved REAL,cost REAL,state TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS calls_day ON calls(day)")
        self.db.execute('CREATE TABLE IF NOT EXISTS translations(key TEXT PRIMARY KEY, passages_json TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS version_requests(version_id TEXT,content_hash TEXT,state TEXT,response_json TEXT,PRIMARY KEY(version_id,content_hash))')
        self.db.execute('CREATE TABLE IF NOT EXISTS stage_requests(version_id TEXT,content_hash TEXT,stage TEXT,state TEXT,response_json TEXT,PRIMARY KEY(version_id,content_hash,stage))')
        self.db.execute('CREATE TABLE IF NOT EXISTS repair_requeues(version_id TEXT,content_hash TEXT,error_code TEXT,policy TEXT,PRIMARY KEY(version_id,content_hash,error_code,policy))')
        self.db.commit()

    def for_version(self, version_id: str, content_hash: str, prompt: str) -> dict:
        """Persist responses before catalog writes; never replay uncertain spend."""
        self.local.response_format=None
        self.local.model_override=None
        self.local.experience_receipt=False
        with self.lock:
            prior = self.db.execute('SELECT state,response_json FROM version_requests WHERE version_id=? AND content_hash=?',
                                    (version_id, content_hash)).fetchone()
            if prior:
                if prior[0] == 'received':
                    self.local.model_override=None
                    self.local.response_format=None
                    return json.loads(prior[1])
                raise ValueError('provider_request_already_attempted')
            self.db.execute("INSERT INTO version_requests VALUES(?,?,'attempted',NULL)", (version_id, content_hash))
            self.db.commit()
        try:
            result = self(prompt)
        except RuntimeError as error:
            if str(error) in ('monthly_budget_exhausted','provider_http_402'):
                with self.lock:
                    self.db.execute('DELETE FROM version_requests WHERE version_id=? AND content_hash=?', (version_id, content_hash))
                    self.db.commit()
            raise
        with self.lock:
            self.db.execute("UPDATE version_requests SET state='received',response_json=? WHERE version_id=? AND content_hash=?",
                            (json.dumps(result, ensure_ascii=False), version_id, content_hash))
            self.db.commit()
        return result

    def for_stage(self, version_id, content_hash, stage, prompt):
        """One bounded repair per stage, replaying paid output after interruptions."""
        self.local.response_format=None
        self.local.model_override=None
        self.local.experience_receipt=stage=='focus_experience_review_v3'
        title=getattr(self.local,'focus_title',None)
        if title and 'classification' in stage:
            from backend.acquisition.employer_focus import classification_repair_format
            self.local.response_format=classification_repair_format(title)
        elif stage=='focus_experience_v1':
            from backend.application.employer_focus_experience import response_format
            self.local.response_format=response_format()
        elif stage.startswith('language_'):
            from backend.application.job_metadata_rules import language_response_format
            self.local.response_format=language_response_format()
        elif stage in ('specific_function_v2','specific_function_v3'):
            from backend.application.catalog_job_filters import function_response_format
            self.local.response_format=function_response_format()
        elif stage=='focus_experience_v2':
            from backend.application.employer_focus_experience import indexed_response_format
            self.local.response_format=indexed_response_format()
        elif stage=='focus_experience_review_v3':
            from backend.application.employer_focus_experience import indexed_response_format
            self.local.response_format=indexed_response_format()
            self.local.model_override=('openai/gpt-4.1-mini',0.40,1.60)
        if stage.startswith('focus_schema_review_v3'):
            self.local.model_override=('openai/gpt-4.1-mini',0.40,1.60)
        if stage in ('classification_v2','focus_classification_v3','specific_function_v2','specific_function_v3') or stage.startswith(('language_v3','language_v4')):
            self.local.model_override=('openai/gpt-4.1-mini',0.40,1.60)
        with self.lock:
            prior = self.db.execute('SELECT state,response_json FROM stage_requests WHERE version_id=? AND content_hash=? AND stage=?',
                                    (version_id, content_hash, stage)).fetchone()
            if prior:
                if prior[0] == 'received':
                    return json.loads(prior[1])
                raise ValueError('provider_request_already_attempted')
            self.db.execute("INSERT INTO stage_requests VALUES(?,?,?,'attempted',NULL)", (version_id, content_hash, stage))
            self.db.commit()
        try:
            result = self(prompt)
        except RuntimeError as error:
            if str(error) in ('monthly_budget_exhausted','provider_http_402'):
                with self.lock:
                    self.db.execute('DELETE FROM stage_requests WHERE version_id=? AND content_hash=? AND stage=?', (version_id, content_hash, stage))
                    self.db.commit()
            raise
        with self.lock:
            self.db.execute("UPDATE stage_requests SET state='received',response_json=? WHERE version_id=? AND content_hash=? AND stage=?",
                            (json.dumps(result, ensure_ascii=False), version_id, content_hash, stage))
            self.db.commit()
        return result

    def cached_stage(self, version_id, content_hash, stage):
        """Read a received repair without reserving or replaying provider spend."""
        with self.lock:
            row = self.db.execute(
                "SELECT response_json FROM stage_requests WHERE version_id=? AND content_hash=? AND stage=? AND state='received'",
                (version_id, content_hash, stage)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def translation_cache_get(self, key):
        with self.lock:
            row = self.db.execute('SELECT passages_json FROM translations WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def translation_cache_set(self, key, passages):
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO translations VALUES (?,?)', (key, json.dumps(passages, ensure_ascii=False)))
            self.db.commit()

    def remaining(self) -> float:
        day = datetime.now(timezone.utc).date().isoformat()
        with self.lock:
            used = self.db.execute("SELECT COALESCE(SUM(COALESCE(cost,reserved)),0) FROM calls WHERE day>=? AND day<?", (day[:7]+"-01",day[:7]+"-32")).fetchone()[0]
        return self.budget - used

    def __call__(self, prompt: str, *, response_format: dict | None = None, max_tokens: int = 8192) -> dict:
        # UTF-8 bytes upper-bound input tokens; reserve the entire output cap.
        selected_model,prompt_price,completion_price=getattr(self.local,'model_override',None) or (NEMO_MODEL,0.03,0.03)
        format=response_format or getattr(self.local,'response_format',None) or {"type":"json_object"}
        self.local.model_override=None
        self.local.response_format=None
        reserve = ((len(prompt.encode())+len(json.dumps(format).encode())+512)*prompt_price
                   + max_tokens*completion_price)/1_000_000
        identity = uuid4().hex
        with self.lock, self.db:
            # The write lock serializes independent clients as well as threads.
            self.db.execute("BEGIN IMMEDIATE")
            day = datetime.now(timezone.utc).date().isoformat()
            used = self.db.execute("SELECT COALESCE(SUM(COALESCE(cost,reserved)),0) FROM calls WHERE day>=? AND day<?",
                                   (day[:7]+"-01",day[:7]+"-32")).fetchone()[0]
            if used + reserve > self.budget:
                raise RuntimeError("monthly_budget_exhausted")
            self.db.execute("INSERT INTO calls VALUES (?,?,?,NULL,'reserved')", (identity, day, reserve))
        body = {"model": selected_model, "messages": [{"role": "user", "content": prompt}],
                "temperature": 0, "max_tokens": max_tokens, "response_format": format,
                "provider": {"sort": "throughput", "require_parameters": True,
                             "max_price": {"prompt": prompt_price, "completion": completion_price}}}
        request = Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                          headers={"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"], "Content-Type": "application/json"})
        try:
            if self.payment_required.is_set():
                raise RuntimeError("provider_http_402")
            with urlopen(request, timeout=120) as response:
                payload = json.load(response)
        except (HTTPError,RuntimeError) as error:
            if getattr(error,"code",None)!=402 and str(error)!="provider_http_402":
                raise
            self.payment_required.set()
            with self.lock:
                self.db.execute("UPDATE calls SET cost=0,state=? WHERE id=?",
                                ('payment_required' if isinstance(error,HTTPError) else 'held',identity))
                self.db.commit()
            raise RuntimeError("provider_http_402") from None
        usage = payload.get("usage") or {}
        cost = usage.get("cost")
        if not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0:
            cost = reserve
        with self.lock:
            self.db.execute("UPDATE calls SET cost=?,state='received' WHERE id=?", (cost, identity))
            self.db.commit()
        if payload.get("model") != selected_model:
            raise ValueError("unexpected_model")
        result = json.loads(payload["choices"][0]["message"]["content"])
        result["_runr_model"] = selected_model
        if selected_model!=NEMO_MODEL and getattr(self.local,'experience_receipt',False):
            result['_runr_source_passages']=getattr(self.local,'focus_experience_passages',{})
        return result


def claim(limit: int, *, maintain: bool = True) -> tuple[str, list[dict]]:
    timestamp = now()
    if maintain:
        terminal = []  # Terminal source/validation failures need new evidence, not paid retries.
        expired = execute("SELECT version_id FROM job_enrichment_queue WHERE state='processing' "
                          "AND lease_expires_at<? LIMIT ?", (timestamp, limit))
        if terminal:
            ids = [r['version_id'] for r in terminal]
            execute("UPDATE job_enrichment_queue INDEXED BY sqlite_autoindex_job_enrichment_queue_1 "
                    "SET state='pending',next_attempt_at='' WHERE version_id IN (" + ','.join('?' for _ in ids) + ") "
                    "AND state IN ('completed','review_required','source_missing','source_incomplete') "
                    "AND gap_pass_attempted=0", tuple(ids))
        if expired:
            ids = [r['version_id'] for r in expired]
            execute("UPDATE job_enrichment_queue INDEXED BY sqlite_autoindex_job_enrichment_queue_1 "
                    "SET state='pending',lease_token='',lease_expires_at='' WHERE version_id IN (" +
                    ','.join('?' for _ in ids) + ") AND state='processing' AND lease_expires_at<?", (*ids, timestamp))
    token = uuid4().hex
    lease = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    rows = execute("""UPDATE job_enrichment_queue INDEXED BY sqlite_autoindex_job_enrichment_queue_1 SET state='processing',attempts=attempts+1,
        lease_token=?,lease_expires_at=?,updated_at=? WHERE version_id IN (
        SELECT q.version_id FROM job_enrichment_queue q
        WHERE q.state='pending' AND q.next_attempt_at<=?
        AND EXISTS(SELECT 1 FROM canonical_jobs j
            WHERE j.canonical_job_id=q.canonical_job_id AND j.current_version_id=q.version_id
            AND j.lifecycle_state='active')
        AND """ + queue_scope_sql() + """
        ORDER BY q.next_attempt_at,q.version_id LIMIT ?)
        AND state='pending' RETURNING version_id""", (token, lease, timestamp, timestamp, limit))
    if not rows:
        return token, []
    ids = [r["version_id"] for r in rows]
    candidates = execute("""SELECT j.canonical_job_id,q.version_id AS current_version_id,j.title,j.canonical_url,j.first_seen_at,
        CASE WHEN j.current_version_id=q.version_id THEN 1 ELSE 0 END AS version_is_current,
        q.attempts,v.content_hash,v.description,v.payload_json AS version_payload_json,v.location AS version_location,v.apply_url,
        CASE WHEN f.content_hash=v.content_hash AND json_valid(f.filters_json) THEN json_extract(f.filters_json,'$.collar') END AS saved_collar,
        CASE WHEN f.content_hash=v.content_hash AND """ + FILTER_ACCEPTABLE_SQL + """ THEN 1 ELSE 0 END AS filters_ready,
        CASE WHEN q.error_code='english_description_repair' THEN 0
        WHEN d.content_hash=v.content_hash AND """ + DESCRIPTION_ACCEPTABLE_SQL + """ THEN 1 ELSE 0 END AS description_ready
        ,d.provider AS description_provider,d.summary_json AS existing_summary_json
        FROM job_enrichment_queue q JOIN canonical_jobs j ON j.canonical_job_id=q.canonical_job_id
        JOIN job_posting_versions v ON v.version_id=q.version_id
        LEFT JOIN job_filter_intelligence f ON f.version_id=v.version_id
        LEFT JOIN job_description_intelligence d ON d.version_id=v.version_id
        WHERE v.version_id IN (""" + ",".join("?" for _ in ids) + ")",
        tuple(ids))
    for row in candidates:
        if row['description_ready'] and row.get('description_provider') in ('rules','runr_rules'):
            row['description_ready'] = usable_rule_summary(row.get('existing_summary_json'))
    return token, candidates


def english_summary(raw):
    from backend.application.description_translation import source_language
    summary=json.loads(raw or '{}')
    text=' '.join([str(summary.get('overview') or '')] + [item['text']
        for items in summary.values() if isinstance(items,list)
        for item in items if isinstance(item,dict) and isinstance(item.get('text'),str)])
    return bool(text.strip()) and source_language(text)=='en'


def usable_rule_summary(raw):
    summary = json.loads(raw or '{}')
    return any(isinstance(summary.get(section), list) and summary[section]
               for section in SECTIONS) and english_summary(raw)


def save_stage(row: dict, token: str, output: dict) -> None:
    timestamp = now()
    guard = """SELECT 1 FROM job_enrichment_queue q JOIN canonical_jobs j
        ON j.canonical_job_id=q.canonical_job_id AND j.current_version_id=q.version_id
        JOIN job_posting_versions v ON v.version_id=q.version_id AND v.content_hash=q.content_hash
        WHERE q.version_id=? AND q.lease_token=? AND q.content_hash=? AND q.state='processing'"""
    ownership = (row["current_version_id"], token, row["content_hash"])
    if "filters" in output:
        raw = row.get("version_payload_json") or "{}"
        payload = json.loads(raw) if isinstance(raw, str) else raw
        filters = attach_source_metadata(output["filters"], {**payload,'title':row['title']})
        execute("""INSERT INTO job_filter_intelligence
            SELECT ?,?,?,?,?,?,? WHERE EXISTS(""" + guard + """)
            ON CONFLICT(version_id) DO UPDATE SET content_hash=excluded.content_hash,
            filters_json=excluded.filters_json,model=excluded.model,prompt_version=excluded.prompt_version,
            generated_at=excluded.generated_at RETURNING version_id""",
            (row["current_version_id"], row["canonical_job_id"], row["content_hash"], json.dumps(filters, ensure_ascii=False),
             'runr_rules' if filters.get('classification_method') == 'rules' else output.get('filter_model') or NEMO_MODEL, FILTER_PROMPT, timestamp, *ownership))
    if "description" in output:
        d = output["description"]
        cached = execute('SELECT structured_json FROM job_description_intelligence WHERE version_id=? AND content_hash=?',
                         (row['current_version_id'], row['content_hash']))
        if cached:
            previous = json.loads(cached[0]['structured_json'] or '{}')
            for key in ('location', 'work_arrangement', 'employment_type', 'seniority', 'experience_years_min', 'experience_years_max', 'salary'):
                if d['structured_description'].get(key) is None and previous.get(key) is not None:
                    d['structured_description'][key] = previous[key]
        execute("""INSERT INTO job_description_intelligence
            SELECT ?,?,?,?,?,?,?,?,?,?,?,? WHERE EXISTS(""" + guard + """)
            ON CONFLICT(version_id) DO UPDATE SET content_hash=excluded.content_hash,
            summary_json=excluded.summary_json,structured_json=excluded.structured_json,original_json=excluded.original_json,
            provider=excluded.provider,model=excluded.model,prompt_version=excluded.prompt_version,
            generated_at=excluded.generated_at,updated_at=excluded.updated_at RETURNING version_id""",
            (d["version_id"], d["canonical_job_id"], d["content_hash"], json.dumps(d["summary"], ensure_ascii=False),
             json.dumps(d["structured_description"], ensure_ascii=False), json.dumps(d["original_posting"], ensure_ascii=False),
             "openrouter", d.get('model') if d.get('model') in {NEMO_MODEL,'openai/gpt-4.1-mini'} else NEMO_MODEL, d["prompt_version"], timestamp, timestamp, timestamp, *ownership))


def run_gap_pass(row, token, generate):
    cached = execute("""SELECT q.gap_pass_attempted,f.filters_json,d.summary_json,d.structured_json
        FROM job_enrichment_queue q
        LEFT JOIN job_filter_intelligence f ON f.version_id=q.version_id AND f.content_hash=q.content_hash
        LEFT JOIN job_description_intelligence d ON d.version_id=q.version_id AND d.content_hash=q.content_hash
        WHERE q.version_id=? AND q.lease_token=?""", (row['current_version_id'], token))
    if not cached or cached[0]['gap_pass_attempted']:
        return
    def object_value(raw):
        try:
            value=json.loads(raw or '{}')
            return value if isinstance(value,dict) else {}
        except ValueError:
            return {}
    filters,summary,structured = (object_value(cached[0][key]) for key in ('filters_json','summary_json','structured_json'))
    gaps=missing_fields(filters,summary,structured)
    reserved=execute("""UPDATE job_enrichment_queue SET gap_pass_attempted=?,missing_fields_json=?
        WHERE version_id=? AND lease_token=? AND state='processing' AND gap_pass_attempted=0
        AND EXISTS(SELECT 1 FROM canonical_jobs j WHERE j.canonical_job_id=job_enrichment_queue.canonical_job_id
            AND j.current_version_id=job_enrichment_queue.version_id) RETURNING version_id""",
        (1 if gaps else 2,json.dumps(gaps),row['current_version_id'],token))
    if not reserved or not gaps:
        return
    try:
        output,gaps=supplement(row,filters,summary,structured,generate)
        save_stage(row,token,output)
        execute("UPDATE job_enrichment_queue SET missing_fields_json=?,gap_pass_error_code='' WHERE version_id=? AND lease_token=?",
                (json.dumps(gaps),row['current_version_id'],token))
    except Exception as exc:
        if str(exc)=='monthly_budget_exhausted':
            execute("UPDATE job_enrichment_queue SET gap_pass_attempted=0 WHERE version_id=? AND lease_token=?",
                    (row['current_version_id'],token))
            raise
        code='provider_http_'+str(exc.code) if isinstance(exc,HTTPError) else type(exc).__name__
        execute("UPDATE job_enrichment_queue SET gap_pass_error_code=? WHERE version_id=? AND lease_token=?",
                (code,row['current_version_id'],token))


def complete_if_ready(row,token):
    saved = execute("""UPDATE job_enrichment_queue SET state='completed',error_code='',
        lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?
        AND EXISTS(SELECT 1 FROM job_filter_intelligence f WHERE f.version_id=job_enrichment_queue.version_id
            AND f.content_hash=job_enrichment_queue.content_hash AND """ + FILTER_ACCEPTABLE_SQL + """)
        AND EXISTS(SELECT 1 FROM job_description_intelligence d WHERE d.version_id=job_enrichment_queue.version_id
            AND d.content_hash=job_enrichment_queue.content_hash AND """ + DESCRIPTION_ACCEPTABLE_SQL + """)
        RETURNING version_id""", (now(), row["current_version_id"], token))
    return bool(saved)

def process(row: dict, token: str, generate) -> str:
    try:
        if not row.get("version_is_current", True):
            execute("UPDATE job_enrichment_queue SET state='superseded',lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?",
                    (now(), row["current_version_id"], token))
            return "superseded"
        payload = json.loads(row.get('version_payload_json') or '{}')
        from backend.acquisition.listing_visibility import publication_visibility_reason
        blocked=publication_visibility_reason(payload)
        if blocked:
            execute("UPDATE job_enrichment_queue SET state='inactive',error_code=?,lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?",
                    (blocked,now(),row['current_version_id'],token))
            return blocked
        if FOCUS_ONLY:
            from backend.acquisition.employer_focus import scope_reason
            reason = scope_reason(row)
            if reason:
                execute("UPDATE job_enrichment_queue SET state='superseded',error_code=?,lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?",
                        (reason, now(), row['current_version_id'], token))
                return reason
        reason = exclusion_reason({**payload, 'first_seen_at': row.get('first_seen_at', '')})
        if reason:
            execute("UPDATE job_enrichment_queue SET state='superseded',error_code=?,lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?",
                    (reason, now(), row['current_version_id'], token))
            return reason
        def guarded_call(callback,*args):
            valid=execute("""SELECT 1 FROM job_enrichment_queue q JOIN canonical_jobs j
                ON j.canonical_job_id=q.canonical_job_id AND j.current_version_id=q.version_id
                WHERE q.version_id=? AND q.content_hash=? AND q.lease_token=?
                AND q.state='processing' AND q.lease_expires_at>? AND j.lifecycle_state='active'""",
                (row['current_version_id'],row['content_hash'],token,now()))
            if not valid:raise RuntimeError('enrichment_claim_changed')
            return callback(row['current_version_id'],row['content_hash'],*args)
        request = (lambda prompt: guarded_call(generate.for_version,prompt)) if isinstance(generate, NemoClient) else generate
        if isinstance(generate, NemoClient):
            generate.local.focus_title=row['title'] if FOCUS_ONLY else None
            request.for_stage = lambda stage, prompt: guarded_call(generate.for_stage,stage,prompt)
            request.cached_stage = lambda stage: generate.cached_stage(row['current_version_id'], row['content_hash'], stage)
        if row.get('filters_ready'):
            existing=execute('SELECT filters_json FROM job_filter_intelligence WHERE version_id=? AND content_hash=?',(row['current_version_id'],row['content_hash']))
            if existing:
                row['_saved_filters']=json.loads(existing[0]['filters_json'])
                if FOCUS_ONLY:row['_focus_saved_filters']=row['_saved_filters']
        output = {} if row.get('saved_collar') == 'blue' else enrich_version(row, request)
        save_stage(row, token, output)
        if output.get('filters', {}).get('collar') == 'blue' or row.get('saved_collar') == 'blue':
            execute("UPDATE job_enrichment_queue SET state='completed',error_code='blue_collar_excluded',gap_pass_attempted=2,lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?",
                    (now(), row['current_version_id'], token))
            return 'blue_collar_excluded'
        if FOCUS_ONLY:
            from backend.application.employer_focus_experience import needs_review,merge_review,indexed_input,bind_indexed_response
            saved=execute('SELECT filters_json FROM job_filter_intelligence WHERE version_id=? AND content_hash=?',
                (row['current_version_id'],row['content_hash']))
            if saved:
                filters=json.loads(saved[0]['filters_json'])
                from backend.acquisition.employer_focus import business_classification_confirmed
                if not business_classification_confirmed(filters):
                    execute("UPDATE job_enrichment_queue SET state='completed',error_code='business_function_not_selected',lease_token='',lease_expires_at='',updated_at=? WHERE version_id=? AND lease_token=?",(now(),row['current_version_id'],token))
                    return 'business_function_not_selected'
                if needs_review(filters,row['description']):
                    audit_prompt,passages=indexed_input(row['title'],row['description'])
                    generate.local.focus_experience_passages=passages
                    answer=request.for_stage('focus_experience_review_v3',audit_prompt)
                    save_stage(row,token,{'filters':merge_review(filters,bind_indexed_response(answer,passages),row['description'])})
        execute("UPDATE job_enrichment_queue SET gap_pass_attempted=2 WHERE version_id=? AND lease_token=?", (row['current_version_id'], token))
        return "completed" if complete_if_ready(row,token) else "superseded"
    except Exception as exc:
        if getattr(exc, 'partial', None):
            save_stage(row, token, exc.partial)
        code = str(exc) if str(exc) in {"source_missing", "source_incomplete","provider_http_402"} else ("monthly_budget_exhausted" if str(exc) == "monthly_budget_exhausted" else type(exc).__name__)
        if isinstance(exc, HTTPError):
            code = "provider_http_" + str(exc.code)
        elif isinstance(exc, ValueError) and str(exc) in {
            "filter_response_identity_mismatch", "filter_validation_failed", "unexpected_model",
            "description_has_no_supported_facts", "function_missing"}:
            code = str(exc)
        if isinstance(exc,ValueError) and str(exc).startswith('language_'):code=str(exc)
        state = code if code in {"source_missing", "source_incomplete"} else "pending"
        if isinstance(exc, ValueError) and code not in {'source_missing','source_incomplete'}:
            state = 'review_required'
            if str(exc) in {'provider_request_already_attempted', 'description_output_not_english'}:
                code = str(exc)
        if code == "function_missing":
            state = "review_required"
        if code in {"filter_response_identity_mismatch", "filter_validation_failed",
                    "description_has_no_supported_facts"}:
            state = "review_required"
        retry = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
        execute("UPDATE job_enrichment_queue SET state=?,next_attempt_at=?,error_code=?,lease_token='',lease_expires_at='',updated_at=? "
                "WHERE version_id=? AND lease_token=?", (state, retry, code, now(), row["current_version_id"], token))
        return code


def process_isolated(row: dict, token: str, generate) -> str:
    try:
        return process(row, token, generate)
    except Exception as exc:
        # A failed error-state write must not kill unrelated jobs. The durable
        # lease expires so the queue can reclaim this job without replaying its
        # already reserved supplemental pass.
        code = type(exc).__name__
        print(json.dumps({"event": "enrichment_persistence_failed", "version_id": row["current_version_id"],
                          "error_code": code}), flush=True)
        return "persistence_" + code


def requeue_repairable(generate, limit):
    """Revisit cached rejected output once; never retry missing source or uncertain spend."""
    rows = execute('''SELECT q.version_id,q.content_hash,q.error_code,q.canonical_job_id,
        q.version_id AS current_version_id,j.title,v.description,v.payload_json AS version_payload_json,
        CASE WHEN f.content_hash=q.content_hash AND '''+FILTER_ACCEPTABLE_SQL+''' THEN 1 ELSE 0 END AS filters_ready
        FROM job_enrichment_queue q
        JOIN canonical_jobs j ON j.canonical_job_id=q.canonical_job_id AND j.current_version_id=q.version_id
        JOIN job_posting_versions v ON v.version_id=q.version_id
        LEFT JOIN job_filter_intelligence f ON f.version_id=q.version_id
        WHERE q.state='review_required' AND (q.error_code IN
            ('filter_validation_failed','filter_response_identity_mismatch','description_output_not_english','description_has_no_supported_facts')
            OR q.error_code LIKE 'language_%')
        AND j.lifecycle_state='active'
        AND ''' + queue_scope_sql() + '''
        ORDER BY q.updated_at LIMIT ?''', (limit,))
    selected=[]
    with generate.lock:
        for row in rows:
            key=(row['version_id'],row['content_hash'])
            prior=generate.db.execute('SELECT state FROM version_requests WHERE version_id=? AND content_hash=?',key).fetchone()
            stage='classification_v2' if row['error_code'] in ('filter_validation_failed','filter_response_identity_mismatch') else 'description_v1'
            if row['error_code'].startswith('language_'):stage='language_v3'
            repaired=generate.db.execute('SELECT state,response_json FROM stage_requests WHERE version_id=? AND content_hash=? AND stage=?', (*key,stage)).fetchone()
            if (not prior or prior[0]=='received') and not repaired:
                selected.append(row['version_id'])
            elif (repaired and repaired[0]=='received' and FOCUS_ONLY and not stage.startswith('language_')):
                from backend.acquisition.employer_focus import scope_reason
                focus_stage='focus_classification_v3' if stage=='classification_v2' else 'focus_description_v2'
                final=generate.db.execute('SELECT state FROM stage_requests WHERE version_id=? AND content_hash=? AND stage=?',(*key,focus_stage)).fetchone()
                if not scope_reason(row) and not final:
                    selected.append(row['version_id'])
            elif (repaired and repaired[0]=='received' and repaired[1]
                  and row['error_code']=='description_has_no_supported_facts' and row['filters_ready']):
                # A corrected evidence validator can reuse a paid repair. This
                # path validates cached output locally and makes zero requests.
                from backend.application.vps_job_descriptions import build_pilot_description
                try:
                    description=build_pilot_description(row,lambda _: json.loads(repaired[1]),require_source_quotes=True)
                    if english_summary(json.dumps(description['summary'])):
                        selected.append(row['version_id'])
                except (ValueError,TypeError,KeyError):
                    pass
    with generate.lock:
        fresh = []
        by_id = {row['version_id']: row for row in rows}
        for version_id in selected:
            row = by_id[version_id]
            inserted = generate.db.execute('INSERT OR IGNORE INTO repair_requeues VALUES(?,?,?,?)',
                (version_id, row['content_hash'], row['error_code'], 'python-first-metadata-v3'))
            if inserted.rowcount:
                fresh.append(version_id)
        generate.db.commit()
        selected = fresh
    if selected:
        execute("UPDATE job_enrichment_queue SET state='pending',next_attempt_at='',updated_at=? "
                "WHERE state='review_required' AND version_id IN (SELECT value FROM json_each(?))",
                (now(),json.dumps(selected)))
    # Native-language rule output is a fallback, not a completed translation.
    native = execute('''SELECT q.version_id,q.content_hash,d.summary_json FROM job_enrichment_queue q
        JOIN canonical_jobs j ON j.canonical_job_id=q.canonical_job_id AND j.current_version_id=q.version_id
        JOIN job_description_intelligence d ON d.version_id=q.version_id AND d.content_hash=q.content_hash
        WHERE q.state='completed' AND d.provider IN ('rules','runr_rules')
        AND q.error_code<>'blue_collar_excluded' AND j.lifecycle_state='active'
        AND ''' + queue_scope_sql() + '''
        LIMIT ?''', (limit,))
    needs_translation=[row['version_id'] for row in native if not usable_rule_summary(row['summary_json'])]
    if needs_translation:
        execute("UPDATE job_enrichment_queue SET state='pending',error_code='english_description_repair',next_attempt_at='' "
                "WHERE state='completed' AND version_id IN (SELECT value FROM json_each(?))", (json.dumps(needs_translation),))
    return len(selected)+len(needs_translation)


def main() -> int:
    global FOCUS_ONLY
    load_project_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--max-jobs", type=int, default=512)
    parser.add_argument("--runtime-seconds", type=int, default=900)
    parser.add_argument("--monthly-budget", type=float, default=5)
    parser.add_argument('--focus-only', action='store_true',
                        help='Only verified German business candidates, including unpublished staging versions.')
    parser.add_argument("--ledger", type=Path, default=Path("/srv/runr/state/nemo-enrichment-usage.sqlite3"))
    args = parser.parse_args()
    FOCUS_ONLY = args.focus_only
    if not 1 <= args.workers <= 32 or not 1 <= args.max_jobs <= 10000 or not 0 < args.monthly_budget <= 5:
        parser.error("invalid worker, job or budget limit")
    for key in ("OPENROUTER_API_KEY",):
        if not os.environ.get(key):
            parser.error("missing " + key)
    validate_release_provenance()
    execute('SELECT 1')  # Fail before reserving provider spend on a bad binding.
    if FOCUS_ONLY and os.environ.get('DATABASE_BACKEND')=='sqlite' and os.environ.get('SQLITE_DATABASE_PATH'):
        from backend.acquisition.reuse_enrichment import migrate
        from backend.acquisition.storage_evidence import create_catalog_evidence_storage
        receipt=migrate(Path(os.environ['SQLITE_DATABASE_PATH']),create_catalog_evidence_storage(),
            filter_sql=FILTER_ACCEPTABLE_SQL,description_sql=DESCRIPTION_ACCEPTABLE_SQL,
            filter_prompt=FILTER_PROMPT,limit=min(args.max_jobs,50),apply=True)
        print(json.dumps({'event':'visibility_hash_reuse',**receipt}),flush=True)
    # Never reserve provider work during a billing hold.
    marker=args.ledger.with_name('enrichment-credit.json')
    if marker.is_file():
        last=json.loads(marker.read_text())
        if last.get('state')!='available' and 0<=time.time()-last['at']<900:
            print(json.dumps({'event':'enrichment_held','reason':last.get('state')}),flush=True)
            return 75
    try:
        available=credits_available()
        state='available' if available else 'payment_required'
    except Exception:
        available=False
        state='credit_check_failed'
    temporary=marker.with_suffix('.tmp')
    temporary.write_text(json.dumps({'state':state,'at':time.time()}))
    temporary.replace(marker)
    if not available:
        print(json.dumps({'event':'enrichment_held','reason':state}),flush=True)
        return 75
    generate = NemoClient(args.ledger, args.monthly_budget)
    print(json.dumps({'requeued_cached_rejections': requeue_repairable(generate, args.max_jobs)}),flush=True)
    started = time.monotonic()
    counts: dict[str, int] = {}
    attempted = 0
    last_report = started
    exhausted = False
    shutdown = threading.Event()
    previous_termination = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, lambda *_: shutdown.set())
    next_claim = started
    next_maintenance = started
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = set()
        while True:
            stop_claiming = (shutdown.is_set() or generate.payment_required.is_set() or exhausted or attempted + len(pending) >= args.max_jobs
                             or time.monotonic() - started >= args.runtime_seconds
                             or counts.get("monthly_budget_exhausted", 0))
            slots = args.workers - len(pending)
            if not stop_claiming and slots and time.monotonic() >= next_claim:
                if generate.remaining() < 0.005:
                    counts["monthly_budget_exhausted"] = counts.get("monthly_budget_exhausted", 0) + 1
                    stop_claiming = True
                else:
                    try:
                        maintain = time.monotonic() >= next_maintenance
                        token, rows = claim(min(slots, args.max_jobs - attempted - len(pending)), maintain=maintain)
                        if maintain:
                            next_maintenance = time.monotonic() + 60
                    except Exception as exc:
                        # A timed-out claim may have committed. Do not replay it
                        # blindly; its lease will recover any ambiguous rows.
                        counts["claim_failed"] = counts.get("claim_failed", 0) + 1
                        print(json.dumps({"event": "enrichment_claim_failed",
                                          "error_code": type(exc).__name__}), flush=True)
                        next_claim = time.monotonic() + 5
                    else:
                        next_claim = time.monotonic() + 1
                        if not rows:
                            exhausted = True
                            stop_claiming = True
                        pending.update(pool.submit(process_isolated, row, token, generate) for row in rows)
            if not pending:
                if stop_claiming:
                    break
                time.sleep(min(1, max(0, next_claim - time.monotonic())))
                continue
            done, pending = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
            for future in done:
                status = future.result()
                attempted += 1
                counts[status] = counts.get(status, 0) + 1
            if time.monotonic() - last_report >= 30:
                print(json.dumps({"attempted": attempted, "in_flight": len(pending), **counts}), flush=True)
                last_report = time.monotonic()
    signal.signal(signal.SIGTERM, previous_termination)
    print(json.dumps({"attempted": attempted, "seconds": round(time.monotonic() - started, 2),
                      "shutdown_drained":shutdown.is_set(), **counts}), flush=True)
    if generate.payment_required.is_set():
        temporary.write_text(json.dumps({'state':'payment_required','at':time.time()}))
        temporary.replace(marker)
        return 75
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
