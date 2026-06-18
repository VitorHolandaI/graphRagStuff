import argparse
import hashlib
import json
import re
from typing import Any

import ollama

from app.config import settings
from app.neo4j_store import driver, setup_schema


ALLOWED_ENTITY_TYPES = {
    "ORGAO",
    "PROGRAMA",
    "NORMA",
    "ARTIGO",
    "MUNICIPIO",
    "ESTADO",
    "PESSOA",
    "CARGO",
    "VALOR",
    "DATA",
    "PRAZO",
    "OBRIGACAO",
    "REQUISITO",
    "PENALIDADE",
    "PROCEDIMENTO",
    "CONCEITO_JURIDICO",
    "DOCUMENTO",
    "BENEFICIARIO",
}

ALLOWED_RELATION_TYPES = {
    "CITA",
    "ALTERA",
    "REVOGA",
    "REGULAMENTA",
    "EMITIDA_POR",
    "EMITIU",
    "IMPOE_OBRIGACAO",
    "CONCEDE_PERMISSAO",
    "ESTABELECE_PROIBICAO",
    "DEFINE_REQUISITO",
    "ESTABELECE_PRAZO",
    "ESTABELECE_PENALIDADE",
    "APLICA_SE_A",
    "RESPONSAVEL_POR",
    "EXECUTA",
    "BENEFICIA",
    "FUNDAMENTA",
    "COMPROVA",
    "RELACIONADO_A",
}


def preview(value: str, limit: int = 700) -> str:
    text = re.sub(r"\s+", " ", value).strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}..."


def stable_id(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_name(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).lower()


def entity_id(entity_type: str, name: str) -> str:
    return stable_id(f"{entity_type}:{normalize_name(name)}")


def build_prompt(text: str) -> str:
    entity_types = ", ".join(sorted(ALLOWED_ENTITY_TYPES))
    relation_types = ", ".join(sorted(ALLOWED_RELATION_TYPES))
    return f"""
Extraia entidades e relacoes juridicas/administrativas do trecho abaixo, em portugues brasileiro.

Tipos de entidade permitidos:
{entity_types}

Tipos de relacao permitidos:
{relation_types}

Regras:
- Responda somente JSON valido, sem markdown.
- Nao invente informacoes que nao estejam no texto.
- Use nomes curtos e canonicos quando possivel, por exemplo "FNDE", "PNAE", "Lei 14.133/2021".
- Para artigos, use formato como "art. 5o" quando aparecer no texto.
- Inclua evidencia textual curta para cada relacao.
- Se nao encontrar nada, retorne listas vazias.

Formato exato:
{{
  "entities": [
    {{"name": "FNDE", "type": "ORGAO"}}
  ],
  "relationships": [
    {{"source": "Resolução CD/FNDE nº 6/2020", "type": "REGULAMENTA", "target": "PNAE", "evidence": "estabelece normas para execução do PNAE"}}
  ]
}}

Texto:
{text}
""".strip()


def parse_json_response(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def clean_extraction(data: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    entities_by_name: dict[str, dict[str, str]] = {}
    for entity in data.get("entities", []):
        name = str(entity.get("name", "")).strip()
        entity_type = str(entity.get("type", "")).strip().upper()
        if not name or entity_type not in ALLOWED_ENTITY_TYPES:
            continue
        entities_by_name[normalize_name(name)] = {"name": name, "type": entity_type}

    relationships: list[dict[str, str]] = []
    for relation in data.get("relationships", []):
        source = str(relation.get("source", "")).strip()
        target = str(relation.get("target", "")).strip()
        relation_type = str(relation.get("type", "")).strip().upper()
        evidence = str(relation.get("evidence", "")).strip()
        if not source or not target or relation_type not in ALLOWED_RELATION_TYPES:
            continue
        relationships.append(
            {"source": source, "type": relation_type, "target": target, "evidence": evidence[:500]}
        )

    return list(entities_by_name.values()), relationships


def infer_missing_relation_entities(
    entities: list[dict[str, str]], relationships: list[dict[str, str]]
) -> list[dict[str, str]]:
    known = {normalize_name(entity["name"]) for entity in entities}
    result = list(entities)
    for relation in relationships:
        for key in ("source", "target"):
            name = relation[key]
            normalized = normalize_name(name)
            if normalized in known:
                continue
            known.add(normalized)
            result.append({"name": name, "type": "CONCEITO_JURIDICO"})
    return result


def fetch_chunks(limit: int | None, debug: bool) -> list[dict[str, Any]]:
    query = """
    MATCH (c:Chunk)
    WHERE c.legal_enriched IS NULL OR c.legal_enriched = false
    RETURN c.id AS id, c.text AS text, c.index AS index
    ORDER BY c.index
    """
    if limit:
        query += " LIMIT $limit"

    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            rows = session.run(query, limit=limit)
            chunks = [dict(row) for row in rows]
            if debug:
                print(f"[debug] chunks pendentes encontrados: {len(chunks)}")
                for chunk in chunks:
                    print(
                        f"[debug] chunk index={chunk.get('index')} id={chunk.get('id')} texto={preview(chunk.get('text') or '')}"
                    )
            return chunks


def save_extraction(
    chunk_id: str, entities: list[dict[str, str]], relationships: list[dict[str, str]], debug: bool
) -> None:
    entity_rows = [
        {
            "id": entity_id(entity["type"], entity["name"]),
            "name": entity["name"],
            "normalized_name": normalize_name(entity["name"]),
            "type": entity["type"],
        }
        for entity in entities
    ]
    entity_lookup = {normalize_name(row["name"]): row for row in entity_rows}
    if debug:
        print(f"[debug] entidades para salvar: {json.dumps(entity_rows, ensure_ascii=False)}")
        print(f"[debug] relacoes para salvar: {json.dumps(relationships, ensure_ascii=False)}")

    with driver() as drv:
        with drv.session(database=settings.neo4j_database) as session:
            session.run(
                """
                MATCH (c:Chunk {id: $chunk_id})
                UNWIND $entities AS row
                MERGE (e:Entity {id: row.id})
                SET e.name = row.name,
                    e.normalized_name = row.normalized_name,
                    e.type = row.type
                MERGE (c)-[:MENTIONS]->(e)
                """,
                chunk_id=chunk_id,
                entities=entity_rows,
            ).consume()
            if debug:
                print(f"[debug] MENTIONS gravadas para chunk {chunk_id}: {len(entity_rows)}")

            saved_relationships = 0
            for relation in relationships:
                source = entity_lookup.get(normalize_name(relation["source"]))
                target = entity_lookup.get(normalize_name(relation["target"]))
                if not source or not target:
                    continue
                relation_type = relation["type"]
                session.run(
                    f"""
                    MATCH (source:Entity {{id: $source_id}})
                    MATCH (target:Entity {{id: $target_id}})
                    MERGE (source)-[r:{relation_type}]->(target)
                    SET r.evidence = $evidence,
                        r.last_seen_chunk_id = $chunk_id
                    """,
                    source_id=source["id"],
                    target_id=target["id"],
                    evidence=relation["evidence"],
                    chunk_id=chunk_id,
                ).consume()
                saved_relationships += 1
            if debug:
                print(f"[debug] relacoes Entity->Entity gravadas: {saved_relationships}")

            session.run(
                "MATCH (c:Chunk {id: $chunk_id}) SET c.legal_enriched = true",
                chunk_id=chunk_id,
            ).consume()
            if debug:
                print(f"[debug] chunk marcado como legal_enriched=true: {chunk_id}")


def enrich(limit: int | None, debug: bool) -> None:
    print("Configuracao:")
    print(f"  Neo4j: {settings.neo4j_uri} database={settings.neo4j_database}")
    print(f"  Ollama: {settings.ollama_base_url} modelo={settings.ollama_model}")
    print(f"  limit: {limit if limit else 'sem limite'}")
    print("Preparando schema no Neo4j...")
    setup_schema()
    print("Buscando chunks pendentes no Neo4j...")
    chunks = fetch_chunks(limit, debug)
    if not chunks:
        print("Nenhum chunk pendente para enriquecer.")
        print("Se voce ja rodou antes, os chunks podem estar marcados como legal_enriched=true.")
        print("Para ver chunks no Neo4j: MATCH (c:Chunk) RETURN count(c), count(c.legal_enriched)")
        return

    client = ollama.Client(host=settings.ollama_base_url, timeout=300)
    for position, chunk in enumerate(chunks, start=1):
        print(f"Enriquecendo chunk {position}/{len(chunks)}: {chunk['id']}")
        if debug:
            print(f"[debug] texto enviado ao Ollama: {preview(chunk['text'], 1600)}")
        response = client.generate(
            model=settings.ollama_model,
            prompt=build_prompt(chunk["text"]),
            format="json",
            options={"num_ctx": 8192, "num_predict": 1200},
        )
        raw_response = response["response"]
        if debug:
            print(f"[debug] resposta bruta do Ollama: {preview(raw_response, 2000)}")
        data = parse_json_response(response["response"])
        if debug:
            print(f"[debug] JSON parseado: {json.dumps(data, ensure_ascii=False)[:2500]}")
        entities, relationships = clean_extraction(data)
        if debug:
            print(f"[debug] entidades limpas: {json.dumps(entities, ensure_ascii=False)}")
            print(f"[debug] relacoes limpas: {json.dumps(relationships, ensure_ascii=False)}")
        entities = infer_missing_relation_entities(entities, relationships)
        save_extraction(chunk["id"], entities, relationships, debug)
        print(f"  entidades: {len(entities)} | relacoes: {len(relationships)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Enriquece chunks com entidades e relacoes juridicas.")
    parser.add_argument("--limit", type=int, default=None, help="Quantidade maxima de chunks a processar.")
    parser.add_argument("--debug", action="store_true", help="Imprime detalhes de cada etapa.")
    args = parser.parse_args()
    enrich(args.limit, args.debug)


if __name__ == "__main__":
    main()
