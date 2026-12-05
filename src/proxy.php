<?php
declare(strict_types=1);

require_once __DIR__ . '/http.php';

/**
 * Proxy /api/* → serviços do projeto.
 *
 *   /api/saude                       estado de G1, G3 e G4
 *   /api/dominio/<rota>              GET  G1 (vocabulários, schemas, fixtures)
 *   /api/catalogo/<rota>             GET  G4 (/v1/objetos...)
 *   /api/ingestao/v1/submissoes...   POST/GET G3 (envio com Idempotency-Key)
 *
 * Só rotas conhecidas passam; os tokens são injetados aqui.
 */
function tratar_api(array $cfg, string $path): void
{
    $method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
    $query  = $_SERVER['QUERY_STRING'] ?? '';

    if ($path === '/api/saude') {
        responder_json(200, estado_servicos($cfg));
        return;
    }

    if (!preg_match('#^/api/(dominio|catalogo|ingestao)(/.*)$#', $path, $m)) {
        responder_json(404, ['codigo' => 'ROTA_NAO_ENCONTRADA', 'mensagem' => 'Rota não encontrada.']);
        return;
    }
    [, $alvo, $rota] = $m;
    $decodificada = rawurldecode($rota);
    if (str_contains($decodificada, '..')) {
        responder_json(400, ['codigo' => 'REQUISICAO_INVALIDA', 'mensagem' => 'Caminho inválido.']);
        return;
    }

    $headers = ['Accept' => 'application/json, application/geo+json'];
    $corpo = null;

    switch ($alvo) {
        case 'dominio':
            $permitida = $method === 'GET' && preg_match('#^/(saude|vocabularios(/[A-Za-z]+)?|fixtures/campus)$#', $decodificada);
            $base = $cfg['services']['g1'];
            break;

        case 'catalogo':
            $permitida = $method === 'GET' && preg_match('#^/v1/objetos(/[^/]+(/versoes(/[0-9]+)?)?)?$#', $decodificada);
            $base = $cfg['services']['g4'];
            $headers['Authorization'] = 'Bearer ' . $cfg['tokens']['g4'];
            break;

        default: // ingestao
            $permitida = ($method === 'POST' && $decodificada === '/v1/submissoes')
                || ($method === 'GET' && preg_match('#^/v1/submissoes/[0-9a-fA-F-]{36}$#', $decodificada));
            $base = $cfg['services']['g3'];
            $headers['Authorization'] = 'Bearer ' . $cfg['tokens']['g3'];
            if ($method === 'POST') {
                $headers['Content-Type'] = 'application/json';
                $chave = $_SERVER['HTTP_IDEMPOTENCY_KEY'] ?? '';
                if ($chave !== '') {
                    $headers['Idempotency-Key'] = $chave;
                }
                $corpo = file_get_contents('php://input') ?: '';
            }
    }

    if (!$permitida) {
        responder_json(405, ['codigo' => 'METODO_NAO_PERMITIDO', 'mensagem' => 'Operação não disponível pelo G5.']);
        return;
    }

    $rid = $_SERVER['HTTP_X_REQUEST_ID'] ?? '';
    if (preg_match('/^[A-Za-z0-9._-]{1,64}$/', $rid)) {
        $headers['X-Request-Id'] = $rid;
    }

    $url = $base . $rota . ($query !== '' ? '?' . $query : '');
    $r = http_call($method, $url, $headers, $corpo, $cfg['timeout']);

    if ($r['status'] === 0) {
        responder_json(502, [
            'codigo'   => 'SERVICO_INDISPONIVEL',
            'mensagem' => 'Não foi possível falar com o serviço ' . strtoupper(['dominio' => 'g1', 'catalogo' => 'g4', 'ingestao' => 'g3'][$alvo]) . '.',
        ]);
        return;
    }

    http_response_code($r['status']);
    header('Content-Type: ' . ($r['headers']['content-type'] ?? 'application/json'));
    foreach (['etag', 'location', 'x-request-id'] as $h) {
        if (isset($r['headers'][$h])) {
            header($h . ': ' . $r['headers'][$h]);
        }
    }
    echo $r['body'];
}

function responder_json(int $status, array $dados): void
{
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($dados, JSON_UNESCAPED_UNICODE);
}

/** @return array<string, array{nome:string, ok:bool, detalhe:string}> */
function estado_servicos(array $cfg): array
{
    $checks = [
        'g1' => ['G1 · Domínio',   $cfg['services']['g1'] . '/saude', []],
        'g4' => ['G4 · Catálogo',  $cfg['services']['g4'] . '/v1/objetos?limite=1', ['Authorization' => 'Bearer ' . $cfg['tokens']['g4']]],
        'g3' => ['G3 · Ingestão',  $cfg['services']['g3'] . '/v1/submissoes?limite=1', ['Authorization' => 'Bearer ' . $cfg['tokens']['g3']]],
    ];
    $out = [];
    foreach ($checks as $k => [$nome, $url, $h]) {
        $r = http_call('GET', $url, $h, null, 2.0);
        // G3 responde 403 ao autor na listagem de revisão: o serviço está no ar.
        $ok = $r['status'] > 0 && $r['status'] < 500 && $r['status'] !== 401;
        $out[$k] = ['nome' => $nome, 'ok' => $ok, 'detalhe' => $r['status'] === 0 ? 'sem resposta' : 'HTTP ' . $r['status']];
    }
    return $out;
}
