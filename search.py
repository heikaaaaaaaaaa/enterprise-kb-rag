import json
import math
from threading import Lock

from build_index import DATA_DIR, INDEX_PATH, collect_index, save_index, tokenize

K1 = 1.2
B = 0.75


class SearchIndex:
    def __init__(self, index):
        self.chunks_by_id = {chunk["id"]: chunk for chunk in index["chunks"]}
        self.postings = index["postings"]
        self.chunk_count = len(self.chunks_by_id)
        total_tokens = sum(chunk["token_count"] for chunk in self.chunks_by_id.values())
        self.average_length = total_tokens / self.chunk_count if self.chunk_count else 0.0

    def find_candidates(self, query: str) -> dict:
        matches_by_term = {}
        for term in dict.fromkeys(tokenize(query)):
            matches = self.postings.get(term)
            if matches:
                matches_by_term[term] = matches
        return matches_by_term

    def score_candidates(self, query: str) -> dict[str, float]:
        scores = {}
        if self.average_length == 0:
            return scores

        for matches in self.find_candidates(query).values():
            df = len(matches)
            idf = math.log(1 + (self.chunk_count - df + 0.5) / (df + 0.5))

            for chunk_id, tf in matches.items():
                length = self.chunks_by_id[chunk_id]["token_count"]
                length_factor = 1 - B + B * length / self.average_length
                contribution = idf * tf * (K1 + 1) / (tf + K1 * length_factor)
                scores[chunk_id] = scores.get(chunk_id, 0.0) + contribution
        return scores

    def search(self, query: str, top_k: int) -> list[dict]:
        if top_k <= 0:
            return []

        scores = self.score_candidates(query)
        ranked_ids = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))

        results = []
        for chunk_id in ranked_ids[:top_k]:
            chunk = self.chunks_by_id[chunk_id]
            results.append(
                {
                    "id": chunk_id,
                    "source": chunk["source"],
                    "heading": chunk["heading"],
                    "text": chunk["text"],
                    "score": round(scores[chunk_id], 4),
                }
            )
        return results


class IndexStore:
    def __init__(self, data_dir=DATA_DIR, index_path=INDEX_PATH):
        self.data_dir = data_dir
        self.index_path = index_path
        self._reindex_lock = Lock()
        if index_path.exists():
            self.snapshot = SearchIndex(json.loads(index_path.read_text(encoding="utf-8")))
        else:
            self.reindex()

    def reindex(self) -> dict:
        with self._reindex_lock:
            index, document_count = collect_index(self.data_dir)
            snapshot = SearchIndex(index)
            save_index(index, self.index_path)
            self.snapshot = snapshot
            return {"documents": document_count, "chunks": snapshot.chunk_count}


index_store = IndexStore()


def find_candidates(query: str) -> dict:
    return index_store.snapshot.find_candidates(query)


def score_candidates(query: str) -> dict[str, float]:
    return index_store.snapshot.score_candidates(query)


def search(query: str, top_k: int = 3) -> list[dict]:
    return index_store.snapshot.search(query, top_k)


if __name__ == "__main__":
    print("住宿", search("住宿", top_k=3))
    print("报销前两条", len(search("报销", top_k=2)))
    print("无命中", search("zzznomatch8675309"))
