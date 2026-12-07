"""Turn text into embeddings (meaning as numbers) with a small free model that runs locally."""
from functools import lru_cache

from . import config


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding  # imported here so other modules load fast
    return TextEmbedding(model_name=config.EMBED_MODEL)


def embed_notes(texts: list[str]) -> list[list[float]]:
    """Embeddings for handbook notes (the 'passages' we search through)."""
    return [list(v) for v in _model().passage_embed(texts)]


def embed_question(text: str) -> list[float]:
    """Embedding for a user question (the 'query')."""
    return list(next(iter(_model().query_embed(text))))
