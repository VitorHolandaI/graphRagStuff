# GraphRAG Python com Neo4j para PDFs em Portugues

Aplicacao local para consultar PDFs em portugues brasileiro usando Neo4j 5.x, `neo4j-graphrag`, Ollama remoto para LLM e embeddings locais no notebook.

## Subir o Neo4j com Docker

```bash
cp .env.example .env
docker compose up -d neo4j
```

Interface web do Neo4j:

```text
http://localhost:7474
usuario: neo4j
senha: change-me-please
```

Se mudar `NEO4J_PASSWORD` no `.env` depois do primeiro start, apague o volume ou altere a senha no banco. O Neo4j guarda a senha inicial no volume `neo4j_data`.

## Preparar Python no Linux

```bash
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Por padrao os embeddings rodam em CPU local (`EMBEDDING_DEVICE=cpu`). Se o notebook tiver GPU NVIDIA configurada com PyTorch/CUDA, voce pode trocar para `EMBEDDING_DEVICE=cuda`.

## Configurar Ollama remoto

Edite `.env`:

```env
OLLAMA_BASE_URL=http://IP_DO_SERVIDOR_OLLAMA:11434
OLLAMA_MODEL=gemma3:4b
```

No servidor remoto do Ollama, garanta que o modelo exista:

```bash
ollama pull gemma3:4b
```

## Ingerir PDFs

Coloque arquivos `.pdf` em `data/pdfs` e rode:

```bash
python -m app.ingest
```

## Enriquecer grafo juridico

Depois da ingestao, extraia entidades e relacoes juridicas dos chunks usando o Ollama remoto:

```bash
python -m app.enrich_graph
```

Para testar em poucos chunks primeiro:

```bash
python -m app.enrich_graph --limit 3
```

Esse passo cria:

```text
(:Chunk)-[:MENTIONS]->(:Entity)
(:Entity)-[:REGULAMENTA|CITA|IMPOE_OBRIGACAO|ESTABELECE_PRAZO|...]->(:Entity)
```

As entidades juridicas extraidas incluem orgaos, normas, artigos, programas, obrigacoes, requisitos, prazos, penalidades, procedimentos e conceitos juridicos.

## Materializar grafo legivel

Depois do enriquecimento, crie uma camada de alto nivel sem embeddings/chunks como centro da visualizacao:

```bash
python -m app.materialize_legal_graph --reset --debug
```

Esse passo transforma `(:Entity {type: "ORGAO"})` em nos mais legiveis:

```text
(:LegalNode:Organization)
(:LegalNode:Program)
(:LegalNode:LegalNorm)
(:LegalNode:LegalArticle)
(:LegalNode:Obligation)
(:LegalNode:Deadline)
(:LegalNode:Sanction)
```

E materializa relacoes diretas:

```text
(:LegalNorm)-[:REGULAMENTA]->(:Program)
(:LegalArticle)-[:IMPOE_OBRIGACAO]->(:Obligation)
(:Obligation)-[:ESTABELECE_PRAZO]->(:Deadline)
(:LegalNorm)-[:CITA|ALTERA|REVOGA]->(:LegalNorm)
```

Queries para leitura no Neo4j Browser:

```cypher
MATCH p=(:LegalNode)-[r]->(:LegalNode)
RETURN p
LIMIT 100;
```

```cypher
MATCH (a:LegalNode)-[r]->(b:LegalNode)
RETURN labels(a) AS origem_tipo,
       a.name AS origem,
       type(r) AS relacao,
       labels(b) AS destino_tipo,
       b.name AS destino,
       r.evidence AS evidencia
LIMIT 100;
```

## Consultar

```bash
python -m app.ask "Quais sao os principais pontos destes documentos?"
```

## Comandos uteis

```bash
docker compose logs -f neo4j
docker compose ps
docker compose down
```

## Referencias usadas no modelo juridico

- LKIF Core: Principled Ontology Development for the Legal Domain, de Rinke Hoekstra, Joost Breuker, Marcello Di Bello e Alexander Boer.
- Repositorio LKIF Core: https://github.com/RinkeHoekstra/lkif-core
- Neo4j: From Legal Documents to Knowledge Graphs: https://neo4j.com/blog/developer/from-legal-documents-to-knowledge-graphs/
# graphRagStuff
