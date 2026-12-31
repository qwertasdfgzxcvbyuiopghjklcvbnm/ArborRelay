"""Local, rebuildable index of explicitly reviewed ArborRelay records (stdlib only).
A trusted caller must select permitted scopes and protect the DB. Not an auth service.
"""
import argparse, hashlib, json, re, sqlite3, sys, unicodedata
from pathlib import PurePosixPath
from datetime import datetime, timezone

KINDS={"decision","constraint","handoff","evidence","milestone","open_question","conversation"}
STATUS={"active","superseded","historical","unverified"}
ROLE={"user","assistant","artifact"}
SHA=re.compile(r"[0-9a-f]{40}")
HASH=re.compile(r"[0-9a-f]{64}")
SCOPE=re.compile(r"[^\s\x00-\x1f]{1,160}")
FIELDS={"id","room","kind","status","role","text","source_path","source_anchor","source_sha256","timestamp"}
SCHEMA="""
CREATE TABLE IF NOT EXISTS snapshots(scope TEXT PRIMARY KEY, revision TEXT NOT NULL, digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records(scope TEXT NOT NULL,id TEXT NOT NULL,room TEXT NOT NULL,kind TEXT NOT NULL,status TEXT NOT NULL,
 role TEXT NOT NULL,text TEXT NOT NULL,source_path TEXT NOT NULL,source_anchor TEXT NOT NULL,source_sha256 TEXT NOT NULL,timestamp TEXT NOT NULL,
 PRIMARY KEY(scope,id),FOREIGN KEY(scope) REFERENCES snapshots(scope));
CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(scope UNINDEXED,id UNINDEXED,tokens);
CREATE INDEX IF NOT EXISTS records_room ON records(scope,room,kind,status,timestamp);
"""

def open_db(path):
    con=sqlite3.connect(path,timeout=10,isolation_level=None)
    con.row_factory=sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    return con

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"))

def checked_scope(scope):
    if not isinstance(scope,str) or not SCOPE.fullmatch(scope) or scope=="main":
        raise ValueError("scope must be one explicit task branch, not main")
    return scope

def is_han(c):return "\u3400"<=c<="\u9fff" or "\U00020000"<=c<="\U0003134f"

def tokens(text):
    text=unicodedata.normalize("NFKC",text).casefold()
    parts=[]
    for word in re.findall(r"[^\W_]+",text):
        # separate CJK runs; emit unigram + bigram and Latin identifiers
        for run in re.findall(r"[\u3400-\u9fff\U00020000-\U0003134f]+|[^\u3400-\u9fff\U00020000-\U0003134f]+",word):
            if is_han(run[0]):
                parts.extend(run)
                parts.extend(run[i:i+2] for i in range(len(run)-1))
            else:parts.append(run)
    return parts

def validate(manifest):
    if not isinstance(manifest,dict) or set(manifest)!={"schema","scope","revision","previous_revision","records"} or type(manifest["schema"]) is not int or manifest["schema"]!=1:
        raise ValueError("invalid manifest schema")
    scope=checked_scope(manifest["scope"])
    revision=manifest["revision"];previous=manifest["previous_revision"]
    if not isinstance(revision,str) or not SHA.fullmatch(revision) or (previous is not None and (not isinstance(previous,str) or not SHA.fullmatch(previous))):
        raise ValueError("revision must be pinned commit SHA")
    if not isinstance(manifest["records"],list):raise ValueError("records must be a list")
    seen=set();records=[]
    for raw in manifest["records"]:
        if not isinstance(raw,dict) or set(raw)!=FIELDS or any(not isinstance(v,str) for v in raw.values()):
            raise ValueError("invalid record fields")
        r=raw.copy()
        for field in ("id","room","source_path","source_anchor"):
            if not r[field] or any(ord(c)<32 for c in r[field]):raise ValueError("empty/control locator")
        if len(r["id"])>180 or len(r["room"])>160 or len(r["text"])>16000 or not r["text"].strip():
            raise ValueError("invalid id/room/content length")
        p=PurePosixPath(r["source_path"])
        if not p.parts or p.is_absolute() or ".." in p.parts or "\\" in r["source_path"] or ":" in r["source_path"] or str(p)!=r["source_path"]:
            raise ValueError("source path must be canonical and repository-relative")
        if r["id"] in seen or r["kind"] not in KINDS or r["status"] not in STATUS or r["role"] not in ROLE or not HASH.fullmatch(r["source_sha256"]):
            raise ValueError("duplicate id or invalid enum/digest")
        seen.add(r["id"])
        # Normalize timestamps to UTC for deterministic ordering.
        dt=datetime.fromisoformat(r["timestamp"].replace("Z","+00:00"))
        if dt.tzinfo is None:raise ValueError("timestamp must include offset")
        r["timestamp"]=dt.astimezone(timezone.utc).isoformat(timespec="microseconds")
        records.append(r)
    records.sort(key=lambda r:r["id"])
    digest=hashlib.sha256(canonical(records).encode()).hexdigest()
    return scope,revision,previous,records,digest

def refresh(con,manifest,*,verify_terms=False):
    scope,revision,previous,records,digest=validate(manifest)
    con.execute("BEGIN IMMEDIATE")
    try:
        old=con.execute("SELECT revision,digest FROM snapshots WHERE scope=?",(scope,)).fetchone()
        same_revision=old is not None and old["revision"]==revision
        if same_revision:
            if old["digest"]!=digest:raise ValueError("same revision, different reviewed manifest")
            # Even an unchanged trusted manifest can repair an incomplete or
            # externally damaged derived index; do not bypass validation.
        else:
            if (old["revision"] if old else None)!=previous:
                raise ValueError("stale predecessor; re-read and reconcile, never overwrite")
            con.execute("INSERT INTO snapshots VALUES(?,?,?) ON CONFLICT(scope) DO UPDATE SET revision=excluded.revision,digest=excluded.digest",(scope,revision,digest))
        # The manifest remains a complete, validated replacement of this scope.
        # Compare canonical records under the same write transaction; keep FTS
        # rowids for unchanged records instead of tokenizing the whole history.
        fields=("id","room","kind","status","role","text","source_path","source_anchor","source_sha256","timestamp")
        existing={r["id"]:tuple(r[f] for f in fields) for r in
                  con.execute("SELECT * FROM records WHERE scope=?",(scope,))}
        incoming={r["id"]:tuple(r[f] for f in fields) for r in records}
        term_rows={}
        term_text={}
        term_select="SELECT rowid,id,tokens FROM terms WHERE scope=?" if verify_terms else "SELECT rowid,id FROM terms WHERE scope=?"
        for row in con.execute(term_select,(scope,)):
            term_rows.setdefault(row["id"],[]).append(row["rowid"])
            if verify_terms:
                term_text[row["rowid"]]=row["tokens"]
        # An old or damaged derived index can have missing, duplicate or
        # orphaned entries. Repair these conservatively within this scope.
        changed={key for key,value in incoming.items()
                 if existing.get(key)!=value or len(term_rows.get(key,[]))!=1}
        removed=set(existing)-incoming.keys()
        invalid_terms=set(term_rows)-incoming.keys()
        # Opt-in deep verification detects a wrong token payload even when
        # each id has exactly one FTS row. Cache the expected payload for
        # repairs to avoid tokenizing each changed item twice.
        checked_words={}
        if verify_terms:
            for key in incoming.keys()-changed:
                values=incoming[key]
                expected=" ".join(tokens(values[5]+" "+values[1]+" "+values[2]))
                if term_text[term_rows[key][0]]!=expected:
                    changed.add(key)
                    checked_words[key]=expected
        for key in sorted(changed|removed|invalid_terms):
            for rowid in term_rows.get(key,[]):
                con.execute("DELETE FROM terms WHERE rowid=?",(rowid,))
            if key in existing and (key in removed or existing[key]!=incoming.get(key)):
                con.execute("DELETE FROM records WHERE scope=? AND id=?",(scope,key))
        for key in sorted(changed):
            values=incoming[key]
            if existing.get(key)!=values:
                con.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?)",(scope,*values))
            words=checked_words[key] if key in checked_words else " ".join(tokens(values[5]+" "+values[1]+" "+values[2]))
            con.execute("INSERT INTO terms VALUES(?,?,?)",(scope,key,words))
        con.execute("COMMIT")
        status=("repaired" if changed or removed or invalid_terms else "unchanged") if same_revision else "updated"
        return {"status":status,"count":len(records)}
    except BaseException:
        con.execute("ROLLBACK");raise

def recall(con,scope,query,room=None,kind=None,limit=5,historical=False):
    checked_scope(scope)
    if not 1<=limit<=100 or kind is not None and kind not in KINDS:raise ValueError("bad limit/kind")
    words=list(dict.fromkeys(tokens(query)))[:64]
    if not words:return []
    # FTS expression is constructed from normalized literal terms, never user syntax.
    terms=" OR ".join('"'+w.replace('"','""')+'"' for w in words)
    where=["r.scope=?","terms.scope=r.scope","terms.id=r.id","terms MATCH ?"]
    args=[scope,terms]
    if room is not None:where.append("r.room=?");args.append(room)
    if kind is not None:where.append("r.kind=?");args.append(kind)
    if not historical:where.append("r.status='active'")
    # FTS5 provides literal matching (including its own tokenizer semantics).
    # Do not use its global BM25 statistics: adding unrelated scopes changes
    # scores and can reorder the same authorized result set. The bounded,
    # document-local lexical score is -h/(h+1+n/10), where h counts distinct
    # highlighted occurrences and n counts words in the stored token payload.
    # Control characters 1 and 2 never occur in payloads produced by tokens().
    # Group by id BEFORE LIMIT so duplicate derived rows cannot consume slots.
    # This is a retrieval heuristic, not a new permission or integrity gate.
    sql="""WITH matched AS (
      SELECT terms.id,highlight(terms,2,char(1),char(2)) AS marking,
        1+length(terms.tokens)-length(replace(terms.tokens,' ','')) AS token_count
      FROM terms JOIN records r ON terms.scope=r.scope AND terms.id=r.id
      WHERE """+" AND ".join(where)+"""
      LIMIT -1
    ), counts AS (
      SELECT id,length(marking)-length(replace(marking,char(1),'')) AS hits,
        token_count FROM matched
    ), scores AS (
      SELECT id,min(-1.0*hits/(hits+1+0.1*token_count)) AS score
      FROM counts GROUP BY id
    ) SELECT r.*,s.revision,scores.score FROM scores
      JOIN records r ON r.id=scores.id AND r.scope=?
      JOIN snapshots s ON s.scope=r.scope
      ORDER BY scores.score,r.timestamp DESC,r.id LIMIT ?"""
    return [dict(row) for row in con.execute(sql,(*args,scope,limit))]

def handoff(con,scope,limit=20):
    checked_scope(scope)
    if not 1<=limit<=100:raise ValueError("bad limit")
    # Round-robin category ranks prevent a long constraint history from
    # hiding the newest checkpoint and unresolved question. This is a
    # retrieval view, not a substitute for loading authoritative rules.
    sql = """WITH ranked AS (
      SELECT r.*,s.revision,ROW_NUMBER() OVER (
        PARTITION BY kind ORDER BY timestamp DESC,id
      ) AS kind_rank
      FROM records r JOIN snapshots s ON r.scope=s.scope
      WHERE r.scope=? AND status='active'
        AND kind IN ('decision','constraint','handoff','open_question','evidence')
    ) SELECT * FROM ranked ORDER BY kind_rank,
      CASE kind WHEN 'handoff' THEN 0 WHEN 'constraint' THEN 1
        WHEN 'decision' THEN 2 WHEN 'open_question' THEN 3 ELSE 4 END,
      timestamp DESC,id LIMIT ?"""
    result=[]
    for row in con.execute(sql,(scope,limit)):
        record=dict(row)
        record.pop("kind_rank")
        result.append(record)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",required=True)
    sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("refresh");a.add_argument("manifest");a.add_argument("--verify-terms",action="store_true",help="retokenize and compare existing FTS payloads; repair this scope")
    a=sub.add_parser("recall");a.add_argument("--scope",required=True);a.add_argument("query");a.add_argument("--room");a.add_argument("--kind",choices=sorted(KINDS));a.add_argument("--historical",action="store_true");a.add_argument("--limit",type=int,default=5)
    a=sub.add_parser("handoff");a.add_argument("--scope",required=True);a.add_argument("--limit",type=int,default=20)
    args=p.parse_args()
    with open_db(args.db) as con:
        if args.cmd=="refresh":
            with open(args.manifest,encoding="utf-8") as f:result=refresh(con,json.load(f),verify_terms=args.verify_terms)
        elif args.cmd=="recall":result=recall(con,args.scope,args.query,args.room,args.kind,args.limit,args.historical)
        else:result=handoff(con,args.scope,args.limit)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":
    try:main()
    except (ValueError,sqlite3.Error) as e:print(str(e),file=sys.stderr);sys.exit(2)
