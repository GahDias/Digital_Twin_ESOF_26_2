# Campus Domain — Grupo 1 · Gêmeo Digital Urbano do Campus

Bounded Context **Campus Domain** (Core Domain & Ontologia GML) do projeto da disciplina de Engenharia de Software
do PPGCA/Mackenzie. Integrantes: Antonio César Luna e Rodolfo Marino de Oliveira.

**Contrato v1.0.0 — aprovado pelos professores e pelos grupos consumidores.** JSON Schema é o único contrato (ADR-009).

## Conteúdo

| Pasta | O que tem | Consumidores |
|---|---|---|
| `schemas/json/` | JSON Schema 2020-12: objetos, modelo do campus, histórico, eventos, vocabulário, relatório | todos |
| `schemas/vocab/` | Vocabulários controlados com rótulos (consumo **obrigatório** pelo G5) e `index.json` | G4, G5 |
| `schemas/jsonld/` | `@context` JSON-LD (termos da linguagem ubíqua → IRIs) | G4 |
| `examples/` | Exemplos válidos e inválidos (um por invariante) derivados do mapa do campus | G2, G3 |
| `campus_domain/` | Biblioteca: domínio, validação, GeoJSON, CityGML, histórico, eventos, auditoria, serviço HTTP | G3 |
| `openapi/` | OpenAPI 3.1 do serviço, com exemplos reais (base do mock Prism) | G3, G5 |
| `docs/` | Linguagem ubíqua, invariantes, ADRs, respostas dos professores, requisitos complementares | todos |
| `tools/` | Geradores do contrato e do OpenAPI, detector de mudanças incompatíveis, conformidade OGC | CI |

## Uso rápido

    pip install -r requirements.txt
    pytest -q --cov=campus_domain                 # harness completo
    python -m campus_domain.servico --porta 8001  # serviço real
    docker compose up -d g1-campus-domain g1-mock # serviço (8081) + mock Prism (4010)

Biblioteca (G3):

    from campus_domain import validar_documento, de_geojson
    docs = de_geojson(feature_desenhada_no_leaflet)          # WGS 84 -> EPSG:31983
    rel = validar_documento(docs[0])
    if not rel.valido: return 422, rel.para_dict()

Serviço (G5): `GET /vocabularios/categoriaUso`, `GET /fixtures/campus?formato=geojson`, `POST /validacao`.

## Versionamento

Política MAJOR/MINOR/PATCH da seção 6.1 do documento do grupo, aplicada no CI por
`tools/detectar_breaking_change.py --base <última tag>`. Tags: `g1-v0.1.0` (apresentada), `g1-v1.0.0` (aprovada).

Geometrias dos exemplos são esquemáticas (mapa ilustrativo, sem base georreferenciada) e definitivas para o projeto (ADR-008).

# Visual Campus Mackenzie · Grupo 5 · Gêmeo Digital Urbano

Interface web do campus: mapa interativo (Leaflet) com os quatro tipos do contrato v1.0.0
(Edificação, Via, Ponto de interesse, Área verde), busca e filtros pelo **catálogo real do G4**,
rótulos vindos dos **vocabulários do G1** (ADR-010) e cadastro por desenho enviado ao **G3**
(`POST /v1/submissoes`, operação `CADASTRO`, fica pendente de revisão).

**Stack:** PHP 8.3 + [Twig](https://twig.symfony.com/) · [Bootstrap 5](https://getbootstrap.com/) · [Bootstrap Icons](https://icons.getbootstrap.com/) · [Leaflet](https://leafletjs.com/) · [Leaflet Draw](https://github.com/Leaflet/Leaflet.draw)

## Como o G5 conversa com o resto

O navegador só fala com o PHP (porta 8080). O `public/index.php` encaminha `/api/*` para os serviços
e injeta os tokens, que nunca chegam ao navegador:

| Rota do G5 | Destino | Uso |
|---|---|---|
| `/api/catalogo/v1/objetos...` | G4 `G4_URL` | busca, filtros, detalhes e versões |
| `/api/ingestao/v1/submissoes` | G3 `G3_URL` | cadastro de edificação/ponto (autor) |
| `/api/dominio/vocabularios/...` | G1 `G1_URL` | vocabulários (também lidos no servidor para montar os formulários) |
| `/api/saude` | G1, G3, G4 | estado exibido nas pílulas do cabeçalho |

Variáveis de ambiente (valores padrão entre parênteses): `G1_URL` (`http://localhost:8001`),
`G3_URL` (`http://localhost:8003`), `G4_URL` (`http://localhost:8004`), `G3_TOKEN` (`token-autor`),
`G4_TOKEN` (`token-leitor`), `HTTP_TIMEOUT` (`6`).

Se o G4 estiver fora do ar, a tela mostra os dados de exemplo de `src/fallback.geojson`
(gerado da fixture do G1, já em WGS 84) e avisa no painel. Se o G1 estiver fora, os vocabulários
são lidos de `schemas/vocab/`.

## Rodar tudo com Docker

```bash
docker compose up -d --build
```

Abra http://localhost:8080. Portas: web 8080 · G1 8081 · G3 8003 · G4 8004 · G2 5432 · mocks 4010/4011/4014.
Para ver só a interface com dados de exemplo: `docker compose up -d --build web` (sobe também as dependências).

## Rodar sem Docker (desenvolvimento)

Pré-requisitos: PHP 8.1+, Composer 2, Node 18+, Python 3.11+.

```bash
composer install          # Twig (vendor/)
npm install               # Bootstrap, Leaflet... copiados para public/lib/

# serviços Python (em outros terminais; veja a seção 4.2 da documentação)
pip install -r requirements-g3.txt -r requirements-g4.txt
python -m campus_domain.servico --porta 8001
INGESTAO_TOKENS='{"token-autor":{"usuario":"autor.demo","perfil":"autor"},"token-revisor":{"usuario":"revisor.demo","perfil":"revisor"}}' \
  python -m uvicorn campus_ingestao.api:criar_app --factory --port 8003
CATALOGO_TOKENS='{"token-leitor":{"usuario":"leitor.demo","perfil":"autor"}}' \
  python -m uvicorn campus_catalog.api:criar_app --factory --port 8004

# interface (o roteador public/index.php trata estáticos e /api/*)
php -S localhost:8080 -t public public/index.php
```

> O mapa usa tiles do OpenStreetMap (padrão), CARTO ou Esri, sem chave de API; precisa de internet.

## Como usar

1. **Explorar:** busque (nome, homenageado, unidade ou rua; sem acentos), ligue/desligue camadas e refine por uso e situação. Clique num item para voar até ele.
2. **Cadastrar:** desenhe um **polígono** (edificação) ou um **marcador** (ponto de interesse). O tipo é definido pela geometria; categorias e situações vêm do G1. Portarias pedem número e endereço; edificações externas pedem endereço. Erros de domínio do G3 (códigos `G1-*`, invariantes `INV-*`) aparecem no formulário.
3. **Eventos:** registro das chamadas reais (método, rota, status, tempo, `X-Request-Id`).

A proposta enviada aparece tracejada no mapa até ser aprovada por um revisor no G3
(`POST /v1/submissoes/{id}/aprovar`). O G4 ainda usa repositório em memória, então a aprovação
não reflete no catálogo até a integração com o G2.

## Estrutura

```
├── Dockerfile / Dockerfile.g1 / Dockerfile.g3   # web (G5), domínio (G1), ingestão (G3)
├── src/config.php        # serviços, tokens, tipos e cores
├── src/vocab.php         # vocabulários do G1 (com reserva em schemas/vocab)
├── src/proxy.php         # proxy /api/* e saúde dos serviços
├── src/fallback.geojson  # dados de exemplo (WGS 84) quando o G4 está fora
├── public/index.php      # roteador + página Twig
├── public/assets/        # app.css (tema Mackenzie) e app.js
└── templates/            # base, index e partials (_brand, _tab_*)
```

## Problemas comuns

| Sintoma | Solução |
|---|---|
| `vendor/autoload.php` não encontrado | `composer install` |
| Sem estilo, mapa em branco ou 404 em `/lib/...` | `npm install` (ou `npm run assets`) |
| Pílula do serviço apagada | O serviço não responde; confira a URL/porta e os tokens (`G3_TOKEN`, `G4_TOKEN`) |
| "Catálogo (G4) indisponível" | Suba o G4 ou use `docker compose up -d --build` |
| Mapa cinza, sem tiles | Verifique a conexão com a internet |
