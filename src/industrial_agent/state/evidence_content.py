"""Separate query-dependent retrieval metadata from versioned source content."""
import copy
import json

RETRIEVAL_FIELDS = frozenset({
    'bm25_score', 'dense_score', 'reranker_score', 'retrieval_ranks',
    'rrf_score', 'fused_score', 'project_lexical_overlap', 'project_retrieval_version',
})


def source_content(content):
    return {k: copy.deepcopy(v) for k, v in content.items() if k not in RETRIEVAL_FIELDS}


def retrieval_metadata(content):
    return {k: copy.deepcopy(v) for k, v in content.items() if k in RETRIEVAL_FIELDS}


def archive_source_evidence(store, task_id, evidence):
    """Append-only source versions; the task evidence map is a current-version index."""
    from .store import canonical, digest, Conflict
    db = store.connection
    db.execute('CREATE TABLE IF NOT EXISTS source_evidence_versions (task_id TEXT, version_key TEXT, record_json TEXT NOT NULL, record_hash TEXT NOT NULL, PRIMARY KEY(task_id,version_key))')
    key = digest([evidence['id'], evidence['content_hash'], evidence['source_version']])
    row = db.execute('SELECT record_json,record_hash FROM source_evidence_versions WHERE task_id=? AND version_key=?', (task_id, key)).fetchone()
    if row is None:
        db.execute('INSERT INTO source_evidence_versions VALUES (?,?,?,?)', (task_id, key, canonical(evidence), digest(evidence)))
        return evidence
    try:
        saved = json.loads(row[0])
        if (digest(saved) != row[1] or saved['content'] != evidence['content']
                or [saved['id'], saved['content_hash'], saved['source_version']] != [evidence['id'], evidence['content_hash'], evidence['source_version']]):
            raise Conflict('immutable source evidence archive mismatch')
    except (ValueError, TypeError, KeyError) as error:
        raise Conflict('immutable source evidence archive integrity failure') from error
    return saved
