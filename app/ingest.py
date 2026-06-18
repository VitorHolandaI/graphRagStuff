import argparse
import hashlib
import re

from app.embeddings import LocalSentenceTransformerEmbeddings
from app.neo4j_store import driver, setup_schema
from app.pdf_loader import chunk_text, read_pdfs
from app.config import settings


def preview(value: str, limit: int = 500) -> str:
    text = re.sub(r"\s+", " ", value).strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}..."


def stable_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def ingest(debug: bool = False) -> None:
    print("Configuracao:")
    print(f"  Neo4j: {settings.neo4j_uri} database={settings.neo4j_database}")
    print(f"  PDF_DIR: {settings.pdf_dir}")
    print(f"  Embedding: {settings.embedding_model} device={settings.embedding_device}")
    print(f"  Chunk: size={settings.chunk_size} overlap={settings.chunk_overlap}")
    print("Preparando schema no Neo4j...")
    setup_schema()
    print("Carregando modelo de embedding local...")
    embedder = LocalSentenceTransformerEmbeddings()
    print("Lendo PDFs...")
    docs = read_pdfs()
    if not docs:
        print(f"Nenhum PDF encontrado em {settings.pdf_dir}")
        return
    print(f"PDFs encontrados com texto extraivel: {len(docs)}")

    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            for path, text in docs:
                document_id = stable_id(str(path.resolve()))
                print(f"Processando PDF: {path.name}")
                print(f"  document_id: {document_id}")
                print(f"  caracteres extraidos: {len(text)}")
                if debug:
                    print(f"  preview texto: {preview(text)}")

                chunks = chunk_text(text)
                print(f"  chunks gerados: {len(chunks)}")
                if debug:
                    for index, chunk in enumerate(chunks[:5]):
                        print(f"  chunk {index} preview: {preview(chunk, 350)}")
                    if len(chunks) > 5:
                        print(f"  ... {len(chunks) - 5} chunks adicionais")

                print("  gerando embeddings locais...")
                embeddings = embedder.embed_documents(chunks)
                print(f"  embeddings gerados: {len(embeddings)}")
                if debug and embeddings:
                    print(f"  dimensao embedding: {len(embeddings[0])}")
                    print(f"  primeiros valores: {embeddings[0][:5]}")

                print("  gravando Document no Neo4j...")
                session.run(
                    """
                    MERGE (d:Document {id: $id})
                    SET d.name = $name, d.path = $path
                    """,
                    id=document_id,
                    name=path.name,
                    path=str(path),
                ).consume()

                rows = []
                for index, chunk in enumerate(chunks):
                    chunk_id = stable_id(f"{document_id}:{index}:{chunk[:80]}")
                    rows.append({"id": chunk_id, "text": chunk, "index": index, "embedding": embeddings[index]})

                print("  gravando Chunks e HAS_CHUNK no Neo4j...")
                session.run(
                    """
                    MATCH (d:Document {id: $document_id})
                    UNWIND $rows AS row
                    MERGE (c:Chunk {id: row.id})
                    SET c.text = row.text,
                        c.index = row.index,
                        c.embedding = row.embedding
                    MERGE (d)-[:HAS_CHUNK]->(c)
                    """,
                    document_id=document_id,
                    rows=rows,
                ).consume()
                print(f"Ingerido: {path.name} ({len(chunks)} chunks)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingere PDFs no Neo4j com chunks e embeddings locais.")
    parser.add_argument("--debug", action="store_true", help="Imprime detalhes de cada etapa.")
    args = parser.parse_args()
    ingest(debug=args.debug)
