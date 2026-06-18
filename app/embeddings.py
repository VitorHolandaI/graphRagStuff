from sentence_transformers import SentenceTransformer

from app.config import settings


class LocalSentenceTransformerEmbeddings:
    def __init__(self) -> None:
        self.model = SentenceTransformer(settings.embedding_model, device=settings.embedding_device)

    def embed_query(self, text: str) -> list[float]:
        query = text if text.startswith("query: ") else f"query: {text}"
        return self.model.encode(query, normalize_embeddings=True).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        passages = [text if text.startswith("passage: ") else f"passage: {text}" for text in texts]
        return self.model.encode(passages, normalize_embeddings=True).tolist()
