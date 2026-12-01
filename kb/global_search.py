"""Bonus — Global summaries (Microsoft GraphRAG style) using Louvain communities.

    python -m kb.global_search --build      # detect communities & summarize with fast tier
    python -m kb.global_search --eval-agg   # evaluate on aggregation questions (q07, q21)
"""
from __future__ import annotations

import argparse
import json
from functools import lru_cache

import networkx as nx

from . import config, llm
from .flat_rag import generate
from .graph_build import load
from .retriever import BM25, tokenize

SUMMARIES_FILE = config.OUT / "community_summaries.json"
SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}

COMMUNITY_SYSTEM = """You summarize one thematic community from a knowledge graph of the Graph Nexus SDK docs.
Write a concise, factual summary (3-5 sentences) covering the main components, APIs, constraints, defaults,
and any unsupported/ignored features mentioned in the facts. Keep exact names and source slugs in [brackets]."""


def _label(g: nx.MultiDiGraph, n: str) -> str:
    return g.nodes[n].get("label", n)


def _summarize_one(item: tuple[int, list[str], list[str], list[str]]) -> dict:
    cid, entities, pages, fact_lines = item
    prompt = (
        f"Community #{cid}\n"
        f"Pages: {', '.join(pages[:15])}\n"
        f"Entities: {', '.join(entities[:25])}\n\n"
        f"Facts:\n" + "\n".join(fact_lines[:40])
    )
    summary = llm.chat(prompt, system=COMMUNITY_SYSTEM, tier="fast", max_tokens=400).strip()
    return {"id": cid, "pages": pages, "entities": entities[:25], "summary": summary}


def build_communities(resolution: float = 1.0) -> dict:
    g = load()
    ug = nx.Graph()
    for u, v, d in g.edges(data=True):
        if d.get("relation") not in SKIP_RELATIONS:
            ug.add_edge(u, v)

    comms = nx.community.louvain_communities(ug, resolution=resolution, seed=42)
    jobs = []
    for cid, nodes in enumerate(sorted(comms, key=len, reverse=True)):
        if len(nodes) < 3:
            continue
        node_set = set(nodes)
        edges = [
            (u, v, d) for u, v, d in g.edges(data=True)
            if u in node_set and v in node_set and d.get("relation") not in SKIP_RELATIONS
        ]
        llm_edges = [e for e in edges if e[2].get("layer") == "llm"]
        if not edges:
            continue
        ordered = llm_edges + [e for e in edges if e[2].get("layer") != "llm"]
        fact_lines = []
        for u, v, d in ordered[:40]:
            src = d.get("source", "")
            line = f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)} [{src}]"
            if d.get("evidence"):
                line += f' "{d["evidence"]}"'
            fact_lines.append(line)
        pages = sorted({n.removeprefix("page:") for n in nodes if n.startswith("page:")})
        entities = sorted({_label(g, n) for n in nodes if not n.startswith("page:")})
        jobs.append((cid, entities, pages, fact_lines))

    llm.reset_usage()
    print(f"  summarizing {len(jobs)} Louvain communities with {config.WORKERS} workers ...")
    summaries = list(llm.imap(_summarize_one, jobs))
    SUMMARIES_FILE.write_text(json.dumps(summaries, indent=1, ensure_ascii=False), encoding="utf-8")
    _load_summaries.cache_clear()
    u = llm.reset_usage()
    return {
        "communities": len(summaries),
        "calls": u.calls,
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "cost_usd": round(u.cost_usd(), 4),
    }


@lru_cache(maxsize=1)
def _load_summaries() -> list[dict]:
    if not SUMMARIES_FILE.exists():
        return []
    return json.loads(SUMMARIES_FILE.read_text(encoding="utf-8"))


def search_communities(question: str, k: int = 2) -> list[dict]:
    comms = _load_summaries()
    if not comms:
        return []
    docs = [tokenize(c["summary"] + " " + " ".join(c.get("entities", []))) for c in comms]
    bm = BM25(docs)
    return [comms[i] for i, _ in bm.top(tokenize(question), k)]


def answer(question: str, k: int = 4) -> dict:
    hits = search_communities(question, k=k)
    context = "\n\n".join(
        f"[community:{c['id']}] (pages: {', '.join(c['pages'][:6])})\n{c['summary']}"
        for c in hits
    )
    pages = list(dict.fromkeys(p for c in hits for p in c.get("pages", [])))
    return {
        "answer": generate(question, context),
        "pages": pages,
        "communities": [c["id"] for c in hits],
        "context_tokens": llm.approx_tokens(context),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--eval-agg", action="store_true")
    args = ap.parse_args()
    if args.build:
        print(json.dumps(build_communities(), indent=2))
    if args.eval_agg:
        from .benchmark import judge, load_questions, page_recall
        qs = [q for q in load_questions() if q["type"] == "aggregation"]
        for q in qs:
            out = answer(q["question"])
            v = judge(q, out["answer"])
            rec = page_recall(out["pages"], q["gold_pages"])
            print(f"{q['id']}: score={v['score']} recall={rec} reason={v['reason']}")
            print(f"  answer: {out['answer'][:200]}...\n")
