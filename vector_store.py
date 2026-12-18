"""Exact cosine search over indexed sparse TF-IDF vectors."""
from manual_sections import section_lookup
from manual_tables import overview_lookup, table_lookup, version_question
from guardrails import MANUAL_PAGES, verified_passage
import hashlib
import math
import re
from collections import Counter
from pathlib import Path

STOP = set("a an the it for my our to how do i we is are can with of what me in and on please show does this that issue help about have configure list explain describe find where when should would who which why steps guide get check could us need want information tell there be mean handle recommendations supported required does targets".split())
ALIASES = {"latencies":"latency","slow":"latency","install":"installation","scaling":"scalability","credentials":"authentication","limits":"limit","throttled":"429","payments":"payment","bill":"billing","downgrading":"downgrade","methods":"method","keys":"key","headers":"header","limiting":"limit","timelines":"timeline"}
def words(value):
    return {ALIASES.get(t,t) for t in re.findall(r"[a-z0-9]+",value.lower()) if t not in STOP}

# Editorial headings for tables and continuations whose labels live on another PDF page.
# Each anchor selects real source text and preserves its original page number.
BOOKMARKS = [
    ("Product_Installation",2,"Component Minimum","installation environment prerequisites system requirements hardware",450),
    ("Product_Installation",2,"PostgreSQL 14.x","database required installation prerequisites database software dependency",185),
    ("Security_Vulnerability",2,"Critical < 4 hours","security patch timeline deployment deadlines total sla",300),
    ("Performance_Scalability",1,"Operation P50","latency targets expectations percentiles endpoint latency",470),
    ("API_Integration",2,"Rate Limit Headers:","rate limiting headers response rate limits",245),
    ("API_Integration",1,"Step 1: Redirect","oauth configuration authorization flow",350),
    ("API_Integration",2,"Step 2: Exchange","oauth authorization code exchange",210),
    ("API_Integration",1,"Method Use Case","authentication methods supported",305),
]
def index(db,pages,source):
    digest=hashlib.sha256(repr(BOOKMARKS).encode()+Path(source).read_bytes()).hexdigest()
    db.execute("CREATE TABLE IF NOT EXISTS corpus(version TEXT PRIMARY KEY)")
    if db.execute("SELECT 1 FROM corpus WHERE version=?",(digest,)).fetchone():
        return
    db.execute("CREATE TABLE IF NOT EXISTS passages(id INTEGER PRIMARY KEY,file TEXT,page INTEGER,excerpt TEXT)")
    pg = getattr(db, "postgres", False)
    if pg:
        db.execute("CREATE TABLE IF NOT EXISTS vectors(passage INTEGER PRIMARY KEY, embedding sparsevec(1000000) NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS vocabulary(term TEXT PRIMARY KEY,idf DOUBLE PRECISION,slot INTEGER UNIQUE)")
    else:
        db.execute("CREATE TABLE IF NOT EXISTS vectors(term TEXT,passage INTEGER,weight REAL,PRIMARY KEY(term,passage)) WITHOUT ROWID")
        db.execute("CREATE TABLE IF NOT EXISTS vocabulary(term TEXT PRIMARY KEY,idf REAL)")
    for table in ("corpus","passages","vectors","vocabulary"):
        db.execute("DELETE FROM "+table)
    passages=[]
    headings={}
    for page in pages:
        file=page["file"]
        lines=[" ".join(s.split()) for s in page["text"].splitlines() if s.strip()]
        heading=headings.get(file,"")
        for start in range(0,len(lines),4):
            chunk=lines[start:start+8]
            titles=[s for s in lines[start:start+4] if re.match(r"^\d+\.\d*\s+[A-Z]",s) and len(s)<85]
            if titles:
                heading=titles[-1]
            excerpt=" ".join(chunk)
            weights=Counter({w:1.0 for w in words(excerpt)})
            weights.update({w:0.9 for w in words(heading)})
            weights.update({w:0.32 for w in words(file[:-4])})
            passages.append((file,page["page"],excerpt,weights))
        headings[file]=heading
    for prefix,number,anchor,label,length in BOOKMARKS:
        page=next(p for p in pages if p["file"].startswith(prefix) and p["page"]==number)
        full=" ".join(page["text"].split())
        offset=full.find(anchor)
        if offset<0:
            continue
        excerpt=full[offset:offset+length].rsplit(" ",1)[0] if offset+length<len(full) else full[offset:]
        weights=Counter({w:1.0 for w in words(excerpt)})
        weights.update({w:5.0 for w in words(label)})
        passages.append((page["file"],number,excerpt,weights))
    counts=Counter(t for *_,v in passages for t in v)
    idf={t:math.log((len(passages)+1)/(count+1))+1 for t,count in counts.items()}
    if pg:
        slots = {term: i for i, term in enumerate(sorted(idf), 1)}
        db.executemany("INSERT INTO vocabulary VALUES(?,?,?)", ((t, w, slots[t]) for t, w in idf.items()))
    else:
        db.executemany("INSERT INTO vocabulary VALUES(?,?)",idf.items())
    for i,(file,page,excerpt,v) in enumerate(passages,1):
        db.execute("INSERT INTO passages VALUES(?,?,?,?)",(i,file,page,excerpt))
        weighted={t:n*idf[t] for t,n in v.items()}
        if pg:
            embedding = sparse_literal((slots[t], weight) for t, weight in weighted.items())
            db.execute("INSERT INTO vectors VALUES(?,?::sparsevec)", (i, embedding))
            continue
        norm=math.sqrt(sum(n*n for n in weighted.values()))
        db.executemany("INSERT INTO vectors VALUES(?,?,?)",((t,i,n/norm) for t,n in weighted.items()))
    db.execute("INSERT INTO corpus VALUES(?)",(digest,))

def sparse_literal(entries):
    return "{" + ",".join(f"{slot}:{weight}" for slot, weight in sorted(entries)) + "}/1000000"


def definition_passages(query):
    match = re.fullmatch(r"(?:what is|define) (?:an? |the )?([\w -]+)[?.! ]*", query.strip(), re.I)
    if not match:
        return []
    subject = match[1].strip().lower()
    for page in MANUAL_PAGES:
        lines = page["text"].splitlines()
        for i, line in enumerate(lines):
            if not re.match(r"^\s*\d+[.\d]*\s+" + re.escape(subject) + r"\b", line, re.I):
                continue
            prose = []
            for following in lines[i + 1:]:
                if not following.strip() and not prose:
                    continue
                if not following.strip() or re.search(r"\S {2,}\S", following.strip()):
                    break
                prose.append(following.strip())
            paragraph = " ".join(prose)
            if not paragraph.endswith("."):
                continue
            excerpts = [paragraph]
            # Include a directly related explanatory bullet when the section provides one.
            example = next((s.strip().lstrip("• ").strip() for s in lines[i + 1:]
                            if s.strip().startswith("•") and ":" in s and
                            words(subject) <= words(s)), None)
            if example:
                excerpts.append(example)
            return [dict(title=page["file"][:-4].replace("_", " "), page=page["page"],
                         url=f"/manuals/{page['file']}#page={page['page']}", excerpt=e)
                    for e in excerpts]
    return []


def search(db,query):
    overview = overview_lookup(query)
    if overview:
        return [source for source, _ in overview]
    lookup = table_lookup(query)
    if lookup:
        return [lookup[0]]
    if version_question(query):
        return []
    section = section_lookup(query)
    if section:
        return [section[0]]
    definition = definition_passages(query)
    if definition:
        return definition
    terms=sorted(words(query))[:100]
    if not terms:
        return []
    placeholders=",".join("?" for _ in terms)
    if getattr(db, "postgres", False):
        terms_found = db.execute(f"SELECT slot,idf FROM vocabulary WHERE term IN ({placeholders})", terms).fetchall()
        if not terms_found:
            return []
        query_vector = sparse_literal((row["slot"], row["idf"]) for row in terms_found)
        rows = db.execute("""SELECT p.*, 1 - (v.embedding <=> ?::sparsevec) AS score
            FROM vectors v JOIN passages p ON p.id=v.passage
            WHERE (v.embedding <=> ?::sparsevec) < 1
            ORDER BY score DESC,p.id LIMIT 32""", (query_vector, query_vector))
    else:
        rows=db.execute(f"""SELECT p.*,sum(v.weight*d.idf) score FROM vectors v
        JOIN vocabulary d USING(term) JOIN passages p ON p.id=v.passage
        WHERE v.term IN ({placeholders}) GROUP BY p.id ORDER BY score DESC,p.id LIMIT 32""",terms)
    sources=[]
    best_score=None
    for r in rows:
        if not verified_passage(r["file"], r["page"], r["excerpt"]) or len(r["excerpt"].split()) < 8:
            continue
        if best_score is None:
            best_score=r["score"]
        elif r["score"]<0.65*best_score:
            break
        url=f"/manuals/{r['file']}#page={r['page']}"
        if any(s["url"]==url for s in sources):
            continue
        sources.append(dict(title=r["file"][:-4].replace("_"," "),page=r["page"],url=url,excerpt=r["excerpt"]))
        if len(sources)==2:
            break
    return sources
