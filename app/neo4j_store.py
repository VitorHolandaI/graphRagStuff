from neo4j import GraphDatabase

from app.config import settings


VECTOR_INDEX = "chunk_embedding_index"
FULLTEXT_INDEX = "chunk_fulltext_index"
EMBEDDING_DIMENSION = 768


def driver():
    return GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )


def setup_schema() -> None:
    queries = [
        "CREATE CONSTRAINT document_id IF NOT EXISTS FOR (d:Document) REQUIRE d.id IS UNIQUE",
        "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
        "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE",
        "CREATE CONSTRAINT legal_node_source_entity_id IF NOT EXISTS FOR (n:LegalNode) REQUIRE n.source_entity_id IS UNIQUE",
        f"""
        CREATE VECTOR INDEX {VECTOR_INDEX} IF NOT EXISTS
        FOR (c:Chunk) ON (c.embedding)
        OPTIONS {{indexConfig: {{
          `vector.dimensions`: {EMBEDDING_DIMENSION},
          `vector.similarity_function`: 'cosine'
        }}}}
        """,
        f"""
        CREATE FULLTEXT INDEX {FULLTEXT_INDEX} IF NOT EXISTS
        FOR (c:Chunk) ON EACH [c.text]
        """,
    ]
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            for query in queries:
                session.run(query).consume()


def clear_database() -> None:
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            session.run("MATCH (n) DETACH DELETE n").consume()
