import argparse
import re

import ollama
from neo4j_graphrag.retrievers import HybridCypherRetriever

from app.config import settings
from app.embeddings import LocalSentenceTransformerEmbeddings
from app.neo4j_store import FULLTEXT_INDEX, VECTOR_INDEX, driver, setup_schema


def preview(value: str, limit: int = 500) -> str:
    text = re.sub(r"\s+", " ", value).strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}..."


def print_debug(enabled: bool, message: str) -> None:
    if enabled:
        print(message, flush=True)


def build_prompt(question: str, context: str) -> str:
    return f"""
Voce e um assistente de GraphRAG especializado em documentos em portugues brasileiro.
Responda apenas com base no contexto recuperado.
Use o texto dos chunks, as entidades e as relacoes juridicas do grafo.
Priorize relacoes explicitas quando a pergunta envolver normas, orgaos, programas,
obrigacoes, prazos, requisitos ou penalidades.
Se o contexto nao trouxer a resposta, diga que nao encontrou essa informacao nos documentos.

Contexto:
{context}

    Pergunta:
{question}
""".strip()


def database_counts() -> dict[str, int]:
    query = """
    MATCH (n)
    RETURN
      count { (d:Document) } AS documents,
      count { (c:Chunk) } AS chunks,
      count { (e:Entity) } AS entities,
      count { (c:Chunk) WHERE c.legal_enriched = true } AS enriched_chunks
    """
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            row = session.run(query).single()
            return dict(row) if row else {}


def ask(question: str, debug: bool = False) -> str:
    print_debug(debug, "Configuracao:")
    print_debug(debug, f"  Neo4j: {settings.neo4j_uri} database={settings.neo4j_database}")
    print_debug(debug, f"  Ollama: {settings.ollama_base_url} modelo={settings.ollama_model}")
    print_debug(debug, f"  Embedding: {settings.embedding_model} device={settings.embedding_device}")
    print_debug(debug, f"  top_k: {settings.top_k}")
    print_debug(debug, "Preparando schema no Neo4j...")
    setup_schema()
    print_debug(debug, "Contando dados no Neo4j...")
    counts = database_counts()
    print_debug(debug, f"  counts: {counts}")
    if counts.get("chunks", 0) == 0:
        return "Nenhum chunk encontrado no Neo4j. Rode primeiro: python -m app.ingest --debug"

    print_debug(debug, "Carregando modelo de embedding local...")
    embedder = LocalSentenceTransformerEmbeddings()

    retrieval_query = """
    MATCH (node)<-[:HAS_CHUNK]-(document:Document)
    OPTIONAL MATCH (node)-[:MENTIONS]->(entity:Entity)
    OPTIONAL MATCH (entity)-[rel]-(related:Entity)
    WITH node, score, document,
         collect(DISTINCT CASE WHEN entity IS NULL THEN NULL ELSE entity.name + ' (' + entity.type + ')' END) AS raw_entities,
         collect(DISTINCT CASE WHEN rel IS NULL THEN NULL ELSE startNode(rel).name + ' -[' + type(rel) + ']-> ' + endNode(rel).name END) AS raw_relationships
    RETURN node.text AS text,
           score,
           {
             document: document.name,
             path: document.path,
             chunk: node.index,
             entities: [x IN raw_entities WHERE x IS NOT NULL],
             relationships: [x IN raw_relationships WHERE x IS NOT NULL]
           } AS metadata
    """

    print_debug(debug, "Executando busca hibrida no Neo4j...")
    with driver() as drv:
        retriever = HybridCypherRetriever(
            driver=drv,
            vector_index_name=VECTOR_INDEX,
            fulltext_index_name=FULLTEXT_INDEX,
            embedder=embedder,
            retrieval_query=retrieval_query,
        )
        result = retriever.search(query_text=question, top_k=settings.top_k)
    print_debug(debug, f"Itens recuperados: {len(result.items)}")
    if not result.items:
        return "Nao encontrei trechos relevantes nos documentos para essa pergunta."

    chunks = []
    for index, item in enumerate(result.items, start=1):
        metadata = item.metadata or {}
        source = metadata.get("document", "documento desconhecido")
        entities = metadata.get("entities") or []
        relationships = metadata.get("relationships") or []
        content = str(item.content)
        print_debug(
            debug,
            f"Resultado {index}: fonte={source} chunk={metadata.get('chunk')} entidades={len(entities)} relacoes={len(relationships)} texto={preview(content, 350)}",
        )
        chunks.append(
            "\n".join(
                [
                    f"Fonte: {source}",
                    f"Chunk: {metadata.get('chunk', 'desconhecido')}",
                    f"Entidades: {', '.join(entities) if entities else 'nenhuma'}",
                    f"Relacoes: {'; '.join(relationships) if relationships else 'nenhuma'}",
                    "Texto:",
                    content,
                ]
            )
        )

    context = "\n\n---\n\n".join(chunks)
    print_debug(debug, f"Contexto montado: {len(context)} caracteres")
    print_debug(debug, "Chamando Ollama remoto para gerar resposta...")
    client = ollama.Client(host=settings.ollama_base_url, timeout=300)
    response = client.generate(
        model=settings.ollama_model,
        prompt=build_prompt(question, context),
        options={"num_ctx": 8192, "num_predict": 1024},
    )
    print_debug(debug, "Resposta recebida do Ollama.")
    return response["response"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Consulta PDFs via GraphRAG juridico.")
    parser.add_argument("question", nargs="+", help="Pergunta para os documentos.")
    parser.add_argument("--debug", action="store_true", help="Imprime detalhes de cada etapa.")
    args = parser.parse_args()
    print(ask(" ".join(args.question), debug=args.debug))
