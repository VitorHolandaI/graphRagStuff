import argparse

from app.config import settings
from app.neo4j_store import driver, setup_schema


ENTITY_LABELS = {
    "ORGAO": "Organization",
    "PROGRAMA": "Program",
    "NORMA": "LegalNorm",
    "ARTIGO": "LegalArticle",
    "MUNICIPIO": "Municipality",
    "ESTADO": "State",
    "PESSOA": "Person",
    "CARGO": "Role",
    "VALOR": "MonetaryValue",
    "DATA": "DateValue",
    "PRAZO": "Deadline",
    "OBRIGACAO": "Obligation",
    "REQUISITO": "Requirement",
    "PENALIDADE": "Sanction",
    "PROCEDIMENTO": "Procedure",
    "CONCEITO_JURIDICO": "LegalConcept",
    "DOCUMENTO": "LegalDocument",
    "BENEFICIARIO": "Beneficiary",
}

RELATIONSHIPS = {
    "CITA": "CITA",
    "ALTERA": "ALTERA",
    "REVOGA": "REVOGA",
    "REGULAMENTA": "REGULAMENTA",
    "EMITIU": "EMITIU",
    "EMITIDA_POR": "EMITIDA_POR",
    "IMPOE_OBRIGACAO": "IMPOE_OBRIGACAO",
    "CONCEDE_PERMISSAO": "CONCEDE_PERMISSAO",
    "ESTABELECE_PROIBICAO": "ESTABELECE_PROIBICAO",
    "DEFINE_REQUISITO": "DEFINE_REQUISITO",
    "ESTABELECE_PRAZO": "ESTABELECE_PRAZO",
    "ESTABELECE_PENALIDADE": "ESTABELECE_PENALIDADE",
    "APLICA_SE_A": "APLICA_SE_A",
    "RESPONSAVEL_POR": "RESPONSAVEL_POR",
    "EXECUTA": "EXECUTA",
    "BENEFICIA": "BENEFICIA",
    "FUNDAMENTA": "FUNDAMENTA",
    "COMPROVA": "COMPROVA",
    "RELACIONADO_A": "RELACIONADO_A",
}


def reset_materialized_graph() -> None:
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            session.run("MATCH (n:LegalNode) DETACH DELETE n").consume()


def materialize_nodes(debug: bool) -> int:
    total = 0
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            for entity_type, label in ENTITY_LABELS.items():
                result = session.run(
                    f"""
                    MATCH (e:Entity {{type: $entity_type}})
                    MERGE (n:LegalNode:{label} {{source_entity_id: e.id}})
                    SET n.name = e.name,
                        n.normalized_name = e.normalized_name,
                        n.entity_type = e.type
                    RETURN count(n) AS count
                    """,
                    entity_type=entity_type,
                ).single()
                count = int(result["count"] if result else 0)
                total += count
                if debug and count:
                    print(f"{label}: {count} nos")
    return total


def materialize_mentions(debug: bool) -> int:
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            result = session.run(
                """
                MATCH (c:Chunk)-[:MENTIONS]->(e:Entity)
                MATCH (n:LegalNode {source_entity_id: e.id})
                MERGE (c)-[:SUPPORTS]->(n)
                RETURN count(n) AS count
                """
            ).single()
            count = int(result["count"] if result else 0)
            if debug:
                print(f"Chunk-[:SUPPORTS]->LegalNode: {count} relacoes")
            return count


def materialize_relationships(debug: bool) -> int:
    total = 0
    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            for source_type, target_type in RELATIONSHIPS.items():
                result = session.run(
                    f"""
                    MATCH (source_entity:Entity)-[source_rel:{source_type}]->(target_entity:Entity)
                    MATCH (source:LegalNode {{source_entity_id: source_entity.id}})
                    MATCH (target:LegalNode {{source_entity_id: target_entity.id}})
                    MERGE (source)-[rel:{target_type}]->(target)
                    SET rel.evidence = source_rel.evidence,
                        rel.last_seen_chunk_id = source_rel.last_seen_chunk_id
                    RETURN count(rel) AS count
                    """
                ).single()
                count = int(result["count"] if result else 0)
                total += count
                if debug and count:
                    print(f"{target_type}: {count} relacoes")
    return total


def materialize(reset: bool, debug: bool) -> None:
    print("Preparando schema no Neo4j...")
    setup_schema()
    if reset:
        print("Removendo grafo legal materializado anterior...")
        reset_materialized_graph()

    print("Criando nos de alto nivel a partir de Entity...")
    nodes = materialize_nodes(debug)
    print(f"Nos LegalNode criados/atualizados: {nodes}")

    print("Ligando chunks aos nos de alto nivel com SUPPORTS...")
    supports = materialize_mentions(debug)
    print(f"Relacoes SUPPORTS criadas/atualizadas: {supports}")

    print("Criando relacoes juridicas legiveis entre nos de alto nivel...")
    relationships = materialize_relationships(debug)
    print(f"Relacoes juridicas criadas/atualizadas: {relationships}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Materializa um grafo juridico de alto nivel para leitura humana.")
    parser.add_argument("--reset", action="store_true", help="Apaga o grafo LegalNode antes de recriar.")
    parser.add_argument("--debug", action="store_true", help="Imprime contagens por label e relacao.")
    args = parser.parse_args()
    materialize(reset=args.reset, debug=args.debug)


if __name__ == "__main__":
    main()
