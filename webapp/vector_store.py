"""Local Vector Database using ChromaDB for semantic paper search."""

import os
from typing import List, Dict, Any, Optional
import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer

# Configuration from environment
CHROMA_PERSIST_DIR = os.environ.get('CHROMA_PERSIST_DIR', './vectordb')
EMBEDDING_MODEL = os.environ.get('LOCAL_EMBEDDING_MODEL', 'all-MiniLM-L6-v2')
COLLECTION_NAME = 'arxiv_papers'


class LocalVectorStore:
    """Local vector store using ChromaDB and sentence-transformers."""

    _instance = None

    def __new__(cls):
        """Singleton pattern for vector store."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        print(f"Initializing local vector store at {CHROMA_PERSIST_DIR}")

        # Initialize embedding model
        self.embedding_model = SentenceTransformer(EMBEDDING_MODEL)

        # Initialize ChromaDB with persistence
        self.client = chromadb.Client(Settings(
            chroma_db_impl="duckdb+parquet",
            persist_directory=CHROMA_PERSIST_DIR,
            anonymized_telemetry=False
        ))

        # Get or create collection
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"description": "arXiv papers embeddings"}
        )

        self._initialized = True
        print(f"Vector store initialized with {self.collection.count()} documents")

    def embed_text(self, text: str) -> List[float]:
        """Generate embedding for text."""
        return self.embedding_model.encode(text).tolist()

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for multiple texts."""
        return self.embedding_model.encode(texts).tolist()

    def add_paper(self, paper: Dict[str, Any]) -> bool:
        """Add a paper to the vector store."""
        arxiv_id = paper.get('arxiv_id', '')
        if not arxiv_id:
            return False

        # Check if paper already exists
        existing = self.collection.get(ids=[arxiv_id])
        if existing['ids']:
            return False  # Already exists

        # Create document text for embedding
        title = paper.get('title', '')
        abstract = paper.get('abstract', '')
        summary = paper.get('summary', '')

        doc_text = f"{title}\n\n{abstract}\n\n{summary}"

        # Generate embedding
        embedding = self.embed_text(doc_text)

        # Store in ChromaDB
        self.collection.add(
            ids=[arxiv_id],
            embeddings=[embedding],
            documents=[doc_text],
            metadatas=[{
                'arxiv_id': arxiv_id,
                'title': title,
                'authors': ', '.join(paper.get('authors', [])[:5]),
                'categories': ', '.join(paper.get('categories', [])),
                'published': paper.get('published', ''),
            }]
        )

        return True

    def add_papers(self, papers: List[Dict[str, Any]]) -> int:
        """Add multiple papers to the vector store."""
        added = 0
        for paper in papers:
            if self.add_paper(paper):
                added += 1

        # Persist to disk
        self.client.persist()
        print(f"Added {added} new papers to vector store")
        return added

    def search(self, query: str, n_results: int = 5) -> List[Dict[str, Any]]:
        """Search for papers similar to query."""
        if self.collection.count() == 0:
            return []

        # Generate query embedding
        query_embedding = self.embed_text(query)

        # Search in ChromaDB
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=min(n_results, self.collection.count()),
            include=['documents', 'metadatas', 'distances']
        )

        # Format results
        papers = []
        for i, arxiv_id in enumerate(results['ids'][0]):
            metadata = results['metadatas'][0][i]
            distance = results['distances'][0][i] if results['distances'] else 0

            papers.append({
                'arxiv_id': arxiv_id,
                'title': metadata.get('title', ''),
                'authors': metadata.get('authors', '').split(', '),
                'categories': metadata.get('categories', '').split(', '),
                'published': metadata.get('published', ''),
                'content': results['documents'][0][i] if results['documents'] else '',
                'relevance_score': 1 - distance,  # Convert distance to similarity
            })

        return papers

    def get_paper(self, arxiv_id: str) -> Optional[Dict[str, Any]]:
        """Get a specific paper by arXiv ID."""
        result = self.collection.get(ids=[arxiv_id], include=['documents', 'metadatas'])

        if not result['ids']:
            return None

        metadata = result['metadatas'][0]
        return {
            'arxiv_id': arxiv_id,
            'title': metadata.get('title', ''),
            'authors': metadata.get('authors', '').split(', '),
            'content': result['documents'][0] if result['documents'] else '',
        }

    def count(self) -> int:
        """Get total number of papers in store."""
        return self.collection.count()

    def delete_paper(self, arxiv_id: str) -> bool:
        """Delete a paper from the store."""
        try:
            self.collection.delete(ids=[arxiv_id])
            self.client.persist()
            return True
        except Exception:
            return False

    def clear(self):
        """Clear all papers from the store."""
        self.client.delete_collection(COLLECTION_NAME)
        self.collection = self.client.create_collection(
            name=COLLECTION_NAME,
            metadata={"description": "arXiv papers embeddings"}
        )
        self.client.persist()


# Convenience functions
_vector_store: Optional[LocalVectorStore] = None


def get_vector_store() -> LocalVectorStore:
    """Get the singleton vector store instance."""
    global _vector_store
    if _vector_store is None:
        _vector_store = LocalVectorStore()
    return _vector_store


def search_papers(query: str, n_results: int = 5) -> List[Dict[str, Any]]:
    """Search for papers using semantic similarity."""
    return get_vector_store().search(query, n_results)


def add_papers_to_store(papers: List[Dict[str, Any]]) -> int:
    """Add papers to the vector store."""
    return get_vector_store().add_papers(papers)
