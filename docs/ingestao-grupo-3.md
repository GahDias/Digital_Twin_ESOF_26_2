# Ingestão de Objetos do Campus — Grupo 3

Versão v0.1 para revisão dos Grupos 1, 2, 4 e 5. O [OpenAPI](../openapi/ingestao.openapi.yaml) descreve o primeiro recorte de cadastro e atualização de Edificação e Ponto de Interesse. O mock e a API local usam o mesmo contrato.

## Fluxo de submissão

1. O Leaflet envia uma `Feature` GeoJSON em WGS 84 com longitude e latitude e os atributos do G1. No cadastro, o G3 gera o IRI. Na atualização, o cliente informa o IRI, a versão esperada e a proposta completa. Omitir um atributo opcional da proposta remove esse atributo do objeto.
2. O G3 converte a geometria para EPSG:31983, valida com o G1 e registra a submissão válida como `PENDENTE`. Uma chave de idempotência por autor evita criar submissões duplicadas em reenvios.
3. O revisor consulta a proposta e usa a `ETag` retornada em `If-Match` ao aprovar ou rejeitar. A revisão da submissão e a versão do objeto são independentes. `412` é uma revisão da submissão desatualizada. `409` na aprovação pode indicar versão do objeto desatualizada, referência que deixou de existir ou submissão já encerrada.
4. A aprovação confirma a escrita com o IRI e a nova versão. A API local grava objeto, histórico e, quando aplicável, o registro do evento na mesma transação. A publicação para o catálogo faz parte da integração com o broker.

## Executar a API local

Na raiz do repositório, com Python 3.11 ou superior, instale as dependências e inicie o serviço. Os tokens abaixo são exemplos para uso local.

```bash
python3 -m venv .ingestao/venv
source .ingestao/venv/bin/activate
python -m pip install -r requirements-g3.txt
export INGESTAO_TOKENS='{"token-autor":{"usuario":"autor.demo","perfil":"autor"},"token-revisor":{"usuario":"revisor.demo","perfil":"revisor"}}'
export INGESTAO_ORIGENS='http://localhost:5173'
python -m uvicorn campus_ingestao.api:criar_app --factory --host 127.0.0.1 --port 8003
```

Abra `http://localhost:8003/docs` para usar o contrato com a API. Nos exemplos de requisição abaixo, use a porta `8003`, o token do autor no envio e o do revisor na decisão. Use o `Location` e a `ETag` devolvidos pela API. A porta `4013` e o cabeçalho `Prefer` são do mock.

A API carrega a fixture do G1 na criação do banco SQLite. Use `INGESTAO_DB` para escolher o arquivo, cujo padrão é `.ingestao/campus.sqlite3`. As submissões, as versões e os eventos pendentes persistem entre reinicializações. Use `INGESTAO_ORIGENS` com uma lista de origens separada por vírgulas para conectar o Leaflet local. Sem `INGESTAO_TOKENS` configurado, as rotas de ingestão recusam acesso. A configuração de identidade compartilhada, a escrita no 3DCityDB e a publicação no RabbitMQ seguem para a etapa de integração.

Para executar os testes do G3:

```bash
python -m pytest -q tests_g3
```

## Executar o mock local

Na raiz do repositório, com Docker Compose:

```bash
docker compose -f docker-compose.g3.yml up -d
```

Também é possível rodar o Prism 5 via Node.js.

```bash
npx @stoplight/prism-cli@5 mock -h 127.0.0.1 -p 4013 openapi/ingestao.openapi.yaml
```

O mock escuta em `http://localhost:4013`. Cada chamada seleciona uma resposta do OpenAPI. Para exercitar a integração, o Prism aceita um token de exemplo. A validação semântica do G1, os perfis dos usuários, a persistência e as transições de estado pertencem à implementação da API.

### Enviar uma atualização

```bash
curl -i http://localhost:4013/v1/submissoes \
  -H 'Authorization: Bearer demo' \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: atualiza-poi-1' \
  --data '{
    "operacao": "ATUALIZACAO",
    "objetoId": "urn:upm:campus-hig:poi:achados-e-perdidos",
    "versaoEsperada": 1,
    "feature": {
      "type": "Feature",
      "geometry": {"type": "Point", "coordinates": [-46.65172371, -23.54774259]},
      "properties": {
        "tipo": "PontoDeInteresse",
        "nome": "Achados e Perdidos",
        "categoria": "achados-e-perdidos"
      }
    }
  }'
```

O exemplo retorna `201` com a submissão pendente. O OpenAPI também inclui os corpos de cadastro de Ponto de Interesse e atualização de Edificação. Para selecionar um exemplo, use `Prefer: code=201, example=cadastroPendente` ou `Prefer: code=201, example=edificacaoPendente` com o corpo correspondente.

### Simular conflito de versão na aprovação

```bash
curl -i -X POST \
  http://localhost:4013/v1/submissoes/5523998e-d9eb-4afd-9422-f863c2abfc96/aprovar \
  -H 'Authorization: Bearer demo' \
  -H 'If-Match: "1"' \
  -H 'Prefer: code=409, example=versaoObjeto'
```

O exemplo `409` indica que a versão esperada era 1 e a versão atual é 2. O mesmo `POST` sem `Prefer` mostra a aprovação bem-sucedida. Para os cenários abaixo, envie `Authorization: Bearer demo` e, quando houver corpo JSON, `Content-Type: application/json`.

| Cenário | Requisição |
| --- | --- |
| Listar submissões para revisão | `GET /v1/submissoes?estado=PENDENTE` |
| Inspecionar a proposta e o resultado | `GET /v1/submissoes/{id}`, com `Prefer: example=aprovada` para ver o resultado |
| Exibir os erros de validação ao enviar | No corpo de atualização, trocar a categoria por `categoria-desconhecida` e enviar `Prefer: code=422, example=categoriaInvalida` |
| Mostrar rejeição com justificativa | `POST /v1/submissoes/{id}/rejeitar` com `If-Match: "1"` e o JSON `{"justificativa":"Ajustar o ponto no mapa antes de reenviar."}` |
| Distinguir revisão da submissão e versão do objeto | Na aprovação, usar `Prefer: code=412` para receber `REVISAO_DESATUALIZADA` |

O mock seleciona exemplos de corpo por meio do cabeçalho `Prefer`. Para simular uma decisão, use a consulta pendente, cuja `ETag` é `"1"`. Ao selecionar um estado final no `GET`, o corpo muda e o Prism mantém a `ETag` de exemplo do endpoint. Para testar a atualização da `ETag`, use a resposta `200` de aprovação ou rejeição. [Guia de mock do Prism](https://github.com/stoplightio/prism/blob/main/docs/guides/01-mocking.md)

## Pontos para revisão das integrações

| Grupo | Ponto para validar |
| --- | --- |
| G1 | Reaproveitar `campus_domain.de_geojson()`, os vocabulários e a validação do domínio. O G3 fornece o IRI ao conversor, preserva código, invariante e caminho dos erros e revalida o contexto espacial na aprovação. Confirmar geração do IRI e os metadados do [histórico canônico](../schemas/json/historico-do-objeto.schema.json). |
| G2 | O contêiner do [PR #1](https://github.com/antoniocesarluna/Digital_Twin_ESOF_26_2/pull/1) é a base proposta, com 3DCityDB v5 e SRID 31983. O G3 propõe preparar o adaptador de escrita. Confirmar o caminho para a gravação do objeto, os schemas e as permissões para histórico e registro durável de eventos. |
| G4 | Confirmar RabbitMQ, a chave `campus.<tipo>` e a fonte consultada após o evento. O G3 prevê publicar `ObjetoUrbanoCadastrado` e `GeometriaAtualizada` conforme o [schema do G1](../schemas/json/evento-de-dominio.schema.json). O consumidor deduplica pelo `idEvento` e preserva a versão mais recente. Notificação de mudança apenas textual requer acordo com G1 e G4. |
| G5 | Confirmar campos do GeoJSON e o uso de `Location`, `ETag`, estados e erros no Leaflet. Validar cadastro, atualização, revisão e conflito com os exemplos do mock. |

O primeiro recorte usa objetos individuais. A importação de arquivos e lotes continua prevista para uma etapa posterior.
