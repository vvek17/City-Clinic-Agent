#!/usr/bin/env python3
"""Chunk KB and embed. Default: deterministic local hash embedding (384-dim, demo only).
Swap embed() with a real model/API in production; keep chunking/metadata/source attribution.
RAG is for FAQs/policies only — hard rules stay in clinic_rules.json/code.
"""
import json, hashlib, math
from pathlib import Path
ROOT=Path(__file__).parent
def chunk(text, size=500, overlap=50):
    return [text[i:i+size] for i in range(0, max(len(text),1), size-overlap)] or [text]
def embed(text, dim=384):
    v=[0.0]*dim
    for tok in text.lower().split():
        h=int(hashlib.sha256(tok.encode()).hexdigest(),16); v[h%dim]+=1.0
    n=math.sqrt(sum(x*x for x in v)) or 1.0
    return [round(x/n,6) for x in v]
def main():
    docs=json.loads((ROOT/"knowledge_base.json").read_text()); out=[]
    for d in docs:
        for i,c in enumerate(chunk(d["body"])):
            out.append({"id":f"{d['id']}_c{i}","document_id":d["id"],"chunk_index":i,"body":c,
                        "metadata":{**d["metadata"],"title":d["title"],"category":d["category"],"version":d["version"]},
                        "embedding":embed(c)})
    (ROOT/"data"/"knowledge_chunks.json").write_text(json.dumps(out,indent=2))
    print(f"chunks={len(out)} dim=384 (hash fallback; use real embeddings in production)")
if __name__=="__main__": main()
