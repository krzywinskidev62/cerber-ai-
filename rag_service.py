from datetime import datetime
#!/usr/bin/env python3
"""
F.R.I.D.A.Y. Fast Vector RAG Knowledge Base — rag_service.py
Indexes local documents (PDF, MD, TXT, PY, JSON) from ~/.local/share/friday-assistant/knowledge/
and workspace ./knowledge/ directory. Uses Ollama embeddings (nomic-embed-text/all-minilm)
with fast local TF-IDF / Cosine similarity vector fallback.
"""

import os
import re
import pickle
import math
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import numpy as np

try:
    import ollama
    HAS_OLLAMA = True
except ImportError:
    HAS_OLLAMA = False

from config import get_config


# ─────────────────────────────────────────────────────────────────────────────
# Simple Local TF-IDF + Cosine Fallback Vector Store
# ─────────────────────────────────────────────────────────────────────────────

def _tokenize(text: str) -> List[str]:
    return [w.lower() for w in re.findall(r"\w+", text) if len(w) > 2]

class SimpleVectorStore:
    def __init__(self):
        self.vocabulary: Dict[str, int] = {}
        self.idf: np.ndarray = np.array([])
        self.doc_vectors: List[np.ndarray] = []

    def fit_transform(self, chunks: List[str]):
        if not chunks:
            return
        words_set = set()
        tokenized_chunks = [_tokenize(c) for c in chunks]
        for tokens in tokenized_chunks:
            words_set.update(tokens)

        vocab = {word: idx for idx, word in enumerate(sorted(words_set))}
        self.vocabulary = vocab
        vocab_size = len(vocab)
        if vocab_size == 0:
            return

        num_docs = len(chunks)
        tf = np.zeros((num_docs, vocab_size), dtype=np.float32)
        df = np.zeros(vocab_size, dtype=np.float32)

        for i, tokens in enumerate(tokenized_chunks):
            if not tokens:
                continue
            for t in tokens:
                if t in vocab:
                    tf[i, vocab[t]] += 1
            tf[i] = tf[i] / len(tokens)
            unique_t = set(tokens)
            for t in unique_t:
                if t in vocab:
                    df[vocab[t]] += 1

        self.idf = np.log((num_docs + 1) / (df + 1)) + 1
        tfidf = tf * self.idf
        norms = np.linalg.norm(tfidf, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self.doc_vectors = list(tfidf / norms)

    def query(self, query_text: str, top_k: int = 3) -> List[Tuple[int, float]]:
        if not self.vocabulary or not self.doc_vectors:
            return []
        tokens = _tokenize(query_text)
        if not tokens:
            return []

        vocab_size = len(self.vocabulary)
        q_vec = np.zeros(vocab_size, dtype=np.float32)
        for t in tokens:
            if t in self.vocabulary:
                q_vec[self.vocabulary[t]] += 1
        if len(tokens) > 0:
            q_vec = q_vec / len(tokens)
        q_tfidf = q_vec * self.idf
        norm = np.linalg.norm(q_tfidf)
        if norm > 0:
            q_tfidf = q_tfidf / norm

        scores = []
        for idx, d_vec in enumerate(self.doc_vectors):
            sim = float(np.dot(q_tfidf, d_vec))
            if sim > 0.05:
                scores.append((idx, sim))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


# ─────────────────────────────────────────────────────────────────────────────
# RAG Service Class
# ─────────────────────────────────────────────────────────────────────────────

class RAGService:
    def __init__(self):
        self.config = get_config()
        self.user_knowledge_dir = Path.home() / ".local" / "share" / "friday-assistant" / "knowledge"
        self.workspace_knowledge_dir = Path.cwd() / "knowledge"
        self.cache_file = self.user_knowledge_dir / "vector_index.pkl"

        self.user_knowledge_dir.mkdir(parents=True, exist_ok=True)
        if self.workspace_knowledge_dir.exists():
            self.workspace_knowledge_dir.mkdir(parents=True, exist_ok=True)

        self.chunks: List[Dict[str, Any]] = []  # {"file": str, "content": str, "embedding": List[float]}
        self.simple_store = SimpleVectorStore()
        self.embedding_model = "nomic-embed-text"
        self._load_or_index()

    # ── Document Extraction & Chunking ────────────────────────────────────────

    def _read_file_content(self, filepath: Path) -> str:
        """Extract text content from TXT, MD, PY, JSON, CSV, PDF."""
        suffix = filepath.suffix.lower()
        if suffix in [".txt", ".md", ".py", ".json", ".csv", ".yaml", ".yml", ".log", ".sh"]:
            try:
                return filepath.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                return ""
        elif suffix == ".pdf":
            try:
                # Try pypdf / PyPDF2 / pdfminer if available
                import pypdf
                reader = pypdf.PdfReader(str(filepath))
                text = ""
                for page in reader.pages:
                    text += page.extract_text() + "\n"
                return text
            except Exception:
                try:
                    import PyPDF2
                    reader = PyPDF2.PdfReader(str(filepath))
                    text = ""
                    for page in reader.pages:
                        text += page.extract_text() + "\n"
                    return text
                except Exception:
                    return ""
        return ""

    def _chunk_text(self, text: str, file_name: str, chunk_size: int = 750, overlap: int = 150) -> List[Dict[str, Any]]:
        """Split document text into overlapping chunks."""
        chunks = []
        clean = text.strip()
        if not clean:
            return chunks

        start = 0
        doc_len = len(clean)
        chunk_idx = 1

        while start < doc_len:
            end = min(start + chunk_size, doc_len)
            chunk_str = clean[start:end].strip()
            if len(chunk_str) > 40:
                chunks.append({
                    "file": file_name,
                    "chunk_id": f"{file_name}#chunk{chunk_idx}",
                    "content": chunk_str,
                    "embedding": None
                })
                chunk_idx += 1
            start += chunk_size - overlap

        return chunks

    # ── Index Building & Cache ────────────────────────────────────────────────

    def _load_or_index(self):
        """Index all text files in knowledge directories or load cached vector index."""
        knowledge_files = []
        for wdir in [self.user_knowledge_dir, self.workspace_knowledge_dir]:
            if wdir.exists():
                for p in wdir.glob("**/*"):
                    rel_parts = p.relative_to(wdir).parts
                    # skip hidden files
                    if any(part.startswith(".") for part in rel_parts):
                        continue
                    if p.is_file() and p.name != "vector_index.pkl" and p.suffix.lower() != ".pdf":
                        knowledge_files.append(p)

        if not knowledge_files:
            self.chunks = []
            return

        all_chunks = []
        for filepath in knowledge_files:
            text = self._read_file_content(filepath)
            if text:
                file_chunks = self._chunk_text(text, filepath.name)
                for c in file_chunks:
                    c["path"] = str(filepath)
                all_chunks.extend(file_chunks)

        self.chunks = all_chunks
        chunk_texts = [c["content"] for c in self.chunks]
        self.simple_store.fit_transform(chunk_texts)

    def refresh_index(self):
        """Re-scan knowledge directories and rebuild vector index."""
        self._load_or_index()

    # ── Intent Router & Search ────────────────────────────────────────────────

    def should_search_rag(self, query: str) -> bool:
        """
        Detect if query references local knowledge, documents, projects, or notes.
        """
        if not self.chunks:
            return False

        q_lower = query.lower()
        rag_keywords = [
            "wiedza", "dokument", "plik", "projekt", "notes", "wersja pliku", "dziennik", "log", "dzisiaj", "aktywność", "wpis", "historia", "raport", "dzisiejsz", "zrobiłem", "dziennik", "dzisiaj", "log",
            "pdf", "md", "kod źródłowy", "w naszej dokumentacji", "baza wiedzy",
            "przepis", "instrukcja", "notatka", "opis projektu"
        ]

        if any(kw in q_lower for kw in rag_keywords):
            return True

        # If knowledge directory contains active files and query is detailed (>15 chars)
        if len(query) > 15 and self.chunks:
            return True

        return False

    def query_knowledge_base(self, query: str, top_k: int = 3) -> Dict[str, Any]:
        from datetime import datetime
        import re
        q_lower = query.lower()
        daily_context = ""
        notes_dir = self.user_knowledge_dir
        
        # 1. Zaawansowana ekstrakcja dat (np. 08.09.2026, 2026-09-08)
        dates_found = re.findall(r"(\d{2})\.(\d{2})\.(\d{4})|(\d{4})-(\d{2})-(\d{2})", query)
        target_dates = []
        for d in dates_found:
            if d[0]: target_dates.append(f"{d[2]}-{d[1]}-{d[0]}") # Konwersja 08.09.2026 -> 2026-09-08
            elif d[3]: target_dates.append(f"{d[3]}-{d[4]}-{d[5]}") # 2026-09-08 -> 2026-09-08
            
        # 2. Wyłapywanie słów kluczowych czasu
        if any(kw in q_lower for kw in ["dziennik", "dzisiaj", "log", "wczoraj", "jutro"]):
            target_dates.append(datetime.now().strftime("%Y-%m-%d"))
            
        # 3. Wczytywanie notatek dziennych
        for t_date in set(target_dates):
            t_file = notes_dir / f"{t_date}.md"
            if not t_file.exists() and notes_dir.exists():
                t_file = next((p for p in notes_dir.rglob(f"{t_date}.md") if ".trash" not in p.parts), t_file)
            if t_file.exists():
                try:
                    daily_context += f"\n[NOTATKA DZIENNA - {t_date}]:\n" + t_file.read_text(encoding="utf-8") + "\n"
                except Exception:
                    pass

        # 4. Sprawdzenie warunków wejścia TF-IDF
        matches = []
        if self.chunks:
            matches = self.simple_store.query(query, top_k=top_k)

        # 5. Bezpieczny powrót – zwraca kontekst, nawet jeśli TF-IDF nic nie znalazł
        if not matches and not daily_context:
            return {"context": "", "sources": [], "best_score": 0.0}

        sources = []
        context_blocks = ["\n[KONTEKST Z LOKALNEJ BAZY WIEDZY RAG]"]
        if daily_context: 
            context_blocks.append(daily_context)
            sources.append("Dziennik")

        for rank, (idx, score) in enumerate(matches, 1):
            chunk = self.chunks[idx]
            fname = chunk["file"]
            content_chunk = chunk["content"]
            if fname not in sources:
                sources.append(fname)
            context_blocks.append(f"Dokument [{rank}]: {fname} (Dopasowanie: {score:.2f})\nFragment: {content_chunk}")

        return {
            "context": "\n\n".join(context_blocks),
            "sources": sources,
            "best_score": max((score for _idx, score in matches), default=1.0 if daily_context else 0.0),
        }

if __name__ == "__main__":
    rag = RAGService()
    print(f"RAG Service initialized. Indexed chunks: {len(rag.chunks)}")
