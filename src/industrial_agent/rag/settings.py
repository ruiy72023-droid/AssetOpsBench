"""One versioned retrieval profile shared by CLI, client and worker."""
import hashlib
import json
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
DEFAULT_POLICY={'min_dense_similarity':0.50,'min_reranker_score':0.50}


def profile():
    path=Path(os.getenv('INDUSTRIAL_RAG_CONFIG',ROOT/'configs/industrial/rag_v2.json'))
    data=json.loads(path.read_text())
    if data['schema']!='industrial_rag_v2':raise ValueError('unsupported retrieval profile')
    corpus=Path(data['corpus'])
    if hashlib.sha256(corpus.read_bytes()).hexdigest()!=data['corpus_sha256']:raise ValueError('active corpus checksum mismatch')
    return data,{'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


def default_corpus():return profile()[0]['corpus']
