# Catálogo e Busca de Objetos do Campus — Grupo 4

Versão v0.1 do contrato e da API de consulta do catálogo. A especificação completa, com requisitos, regras e cenários de aceitação, está em [especificacao-grupo-4.docx](especificacao-grupo-4.docx).

O [OpenAPI](../openapi/catalogo.openapi.yaml) é a fonte de verdade: a API real serve esse mesmo documento em `/openapi.json`, e o mock usa o mesmo arquivo. O contrato ainda é uma **proposta** que depende de aprovação (A-01). A implementação já segue o contrato para que a integração com o G5 comece pelo mock e passe ao provedor real sem mudanças.

## O que o catálogo faz

O catálogo é um modelo de leitura dos objetos publicados: Edificação, Via, Ponto de Interesse e Área Verde. Não cadastra, não altera e não aprova objetos. Esses fluxos pertencem ao G3. O caminho de leitura é **G5 → API do G4 → adaptador do G2 → CityDB**.

| Rota | Resposta | Uso |
| --- | --- | --- |
| `GET /v1/objetos` | `application/geo+json`: `FeatureCollection` com `paginacao` | Busca por texto, tipo, classificação, bbox ou raio |
| `GET /v1/objetos/{objetoId}` | `application/geo+json`: `Feature` | Retrato corrente pelo IRI completo |
| `GET /v1/objetos/{objetoId}/versoes` | `application/json` | Resumo das versões, da mais recente para a mais antiga |
| `GET /v1/objetos/{objetoId}/versoes/{versao}` | `application/json` | Retrato histórico, com a `feature` |

Regras principais:

- Os filtros são combinados por AND.
- Parâmetro desconhecido, repetido, malformado, fora dos limites ou incompatível com o `tipo` retorna `400`. Nenhum filtro é ignorado em silêncio.
- Coordenadas chegam em WGS 84, na ordem longitude, latitude.
- A bbox inclui objetos cuja geometria cruza ou toca o retângulo.
- O raio é medido em metros, em EPSG:31983, até a geometria completa do objeto.
- Os itens vêm ordenados pelo IRI, e o total é contado antes da paginação.
- Uma busca vazia retorna `200`. Uma falha do repositório retorna `503`, nunca uma coleção vazia.
- Os polígonos saem com os anéis na orientação da RFC 7946. As fixtures do G1 estão em sentido horário, e o catálogo corrige a orientação apenas na projeção.

## Executar a API local

Na raiz do repositório, com Python 3.11 ou superior:

```bash
python3 -m venv .catalogo/venv
source .catalogo/venv/bin/activate
python -m pip install -r requirements-g4.txt
export CATALOGO_TOKENS='{"token-leitor":{"usuario":"leitor.demo","perfil":"autor"}}'
export CATALOGO_ORIGENS='http://localhost:5173'
python -m uvicorn campus_catalog.api:criar_app --factory --host 127.0.0.1 --port 8004
```

Os tokens são exemplos locais. Sem `CATALOGO_TOKENS`, todas as rotas recusam acesso. Por padrão, a consulta é permitida aos perfis já usados pelo G3 (`autor`, `revisor`). Use `CATALOGO_PERFIS_CONSULTA` para mudar essa lista até que o acordo de identidade seja fechado (A-03). `CATALOGO_ORIGENS` recebe as origens do G5, separadas por vírgula.

```bash
curl -s 'http://localhost:8004/v1/objetos?tipo=PontoDeInteresse&categoria=achados-e-perdidos&bbox=-46.653,-23.549,-46.650,-23.546' \
  -H 'Authorization: Bearer token-leitor'
curl -s 'http://localhost:8004/v1/objetos?q=computacao' -H 'Authorization: Bearer token-leitor'
curl -s 'http://localhost:8004/v1/objetos?centro=-46.65132821,-23.54799468&raio=60' -H 'Authorization: Bearer token-leitor'
curl -s 'http://localhost:8004/v1/objetos/urn:upm:campus-hig:edificacao:41/versoes' -H 'Authorization: Bearer token-leitor'
```

Com Docker, `docker compose -f docker-compose.g4.yml up -d g4-catalogo` sobe a API em `http://localhost:8004`.

## Executar o mock

```bash
docker compose -f docker-compose.g4.yml up -d g4-mock
# ou, sem Docker:
npx @stoplight/prism-cli@5 mock -h 127.0.0.1 -p 4014 openapi/catalogo.openapi.yaml
```

O mock escuta em `http://localhost:4014` e exige um `Authorization: Bearer` qualquer. Para escolher um exemplo, envie o cabeçalho `Prefer`:

| Cenário | Requisição |
| --- | --- |
| Coleção com Achados e Perdidos | `GET /v1/objetos?tipo=PontoDeInteresse&categoria=achados-e-perdidos` com `Prefer: example=listaPontos` |
| Coleção vazia | `GET /v1/objetos?bbox=-43.2,-22.95,-43.1,-22.9` com `Prefer: example=listaVazia` |
| Edificação 41 com Pavimentos | `GET /v1/objetos/urn:upm:campus-hig:edificacao:41` |
| Versões do 41 e versão 1 | `GET /v1/objetos/urn:upm:campus-hig:edificacao:41/versoes` e `/versoes/1` |
| bbox inválida | `Prefer: code=400, example=bboxInvalida` |
| Filtro incompatível com o tipo | `Prefer: code=400, example=filtroIncompativel` |
| Repositório indisponível | `Prefer: code=503, example=dependenciaIndisponivel` |
| Histórico indisponível | `GET .../versoes` com `Prefer: code=503, example=historicoIndisponivel` |

O mock devolve exemplos, mas não executa buscas, paginação, conversão espacial nem autorização. Os exemplos de sucesso são gerados pela API real a partir da fixture e do histórico publicados pelo G1. Um teste garante que continuem iguais às respostas da implementação.

## Testes e harness

```bash
python -m pytest -q tests_g4 --cov=campus_catalog
```

| Arquivo | O que verifica |
| --- | --- |
| `tests_g4/test_filtros.py` | G4-RN-01 a RN-10: parâmetros, limites e combinações (CT-04, CT-07); busca textual (CT-02) |
| `tests_g4/test_espacial.py` | bbox que toca a borda com o centroide fora (CT-05); raio no limite exato, logo além do limite, até o polígono e sem tratar graus como metros (CT-06); orientação RFC 7946 (CT-03) |
| `tests_g4/test_api.py` | CT-01 a CT-16 contra a API real; cada corpo é validado contra o schema da rota no OpenAPI |
| `tests_g4/test_openapi.py` | OpenAPI 3.1 válido; exemplos conformes e idênticos às respostas reais; enumerações iguais aos vocabulários do G1; limites do contrato iguais aos da implementação |
| `tests_g4/test_pact.py` | CT-17: o consumidor G5 gera o pacto com o Pact e o provedor G4 real o verifica em uvicorn, com estados preparados |

O workflow `.github/workflows/g4-ci.yml` executa ruff, mypy, os testes com cobertura mínima de 85% e um smoke test do mock.

Quando um vocabulário do G1 mudar, `test_enumeracoes_sao_os_vocabularios_do_g1` falha até o contrato do G4 ser atualizado. Esse é o aviso previsto pela política de versionamento do G1 (seção 6.1): um novo valor de vocabulário é uma mudança MINOR.

## Integração

- **G1:** o catálogo usa `campus_domain.para_geojson()` na projeção e lê os vocabulários de `schemas/vocab/`. Resposta ao pedido de "campos indexados para busca" (seção 10.1 do documento do G1):
  - texto: `nome`, `homenageado`, `unidadesOcupantes` e `endereco.logradouro`;
  - classificação: `tipo`, `categoriaUso`, `numeroMapa`, `localizacao`, `situacao`, `categoria`, `classe`, `revestimento` e `cobertura`;
  - espaço: a geometria completa.
- **G2:** a leitura passa pela porta `RepositorioLeitura` (`campus_catalog/repositorio.py`), com as operações `buscar`, `obter`, `listar_versoes` e `obter_versao`. Enquanto o contrato de leitura do G2 não existir (A-02), o `RepositorioEmMemoria` atende essa porta com a fixture e o histórico do Edifício 41 publicados pelo G1. O adaptador do G2 deve:
  - aplicar os predicados no banco;
  - devolver o total filtrado do mesmo retrato de leitura;
  - levantar `DependenciaIndisponivel` em caso de falha ou timeout;
  - levantar `HistoricoIndisponivel` quando não tiver o histórico.

  As exceções ficam em `campus_catalog/erros.py`. Dados que o catálogo não consegue representar, como geometria malformada ou Feature fora do schema do contrato, viram `503 DADOS_INVALIDOS`, e não um `500` ou um `200` fora do contrato.
- **G3:** o catálogo não lê o banco da ingestão. Uma aprovação aparece no catálogo quando o objeto é persistido no repositório do G2. Por isso o primeiro recorte não depende de eventos (A-04).
- **G5:** use o mock em `:4014` e, depois, a API em `:8004`. O pacto de exemplo em `tests_g4/test_pact.py` descreve o que o cliente consome. O G5 pode passar a manter esse lado consumidor.

## Limitações conhecidas

- Só o Edifício 41 tem histórico publicado pelo G1. Para os demais objetos, as rotas de versões retornam `503 HISTORICO_INDISPONIVEL`, em vez de uma versão 1 inventada (CT-14).
- O exemplo de busca da §6.1 da especificação cita a longitude `-46.65172371`, copiada do exemplo do G3. A fixture do G1 tem `-46.65173371`. O contrato usa o valor do G1.
- Sem cursores: a paginação por deslocamento não oferece snapshot entre páginas.
- Consumo de eventos (CT-18), desativação de tipos sem `situacao` (A-05) e meta de desempenho (A-06) continuam pendentes de acordo.

## Decisões pendentes

| ID | Decisão | Envolvidos |
| --- | --- | --- |
| A-01 | Aprovar rotas, projeções, filtros, erros, paginação e limites deste contrato | G4, G5 e professores |
| A-02 | Publicar o contrato de leitura do G2: dados correntes, total consistente e histórico | G2 e G4 |
| A-03 | Acordar o contrato de identidade e permissões | G3, G4 e G5 |
| A-04 | Confirmar a leitura direta no primeiro recorte e o papel dos eventos | G2, G3 e G4 |
| A-05 | Definir a desativação de tipos sem `situacao` | G1, G2, G3 e G4 |
| A-06 | Acordar meta de desempenho, timeout e ambiente de medição | G2, G4 e professores |
