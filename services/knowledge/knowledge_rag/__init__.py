"""V3.0 Knowledge Base: Docling/Lightweight Parser, Tiered Pricing Extractor, and pgvector Hybrid Retriever."""

from knowledge_rag.embeddings import embed_text, embed_texts
from knowledge_rag.ingestion import DuplicateDocumentError, ingest_knowledge_file
from knowledge_rag.retriever import RetrievalResult, extract_query_intent, retrieve_knowledge_for_reply

__all__ = [
    "DuplicateDocumentError",
    "RetrievalResult",
    "embed_text",
    "embed_texts",
    "extract_query_intent",
    "ingest_knowledge_file",
    "retrieve_knowledge_for_reply",
]
