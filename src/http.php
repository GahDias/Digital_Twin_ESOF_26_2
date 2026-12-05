<?php
declare(strict_types=1);

/**
 * Cliente HTTP mínimo (streams do PHP, sem extensão curl).
 *
 * @param array<string,string> $headers
 * @return array{status:int, headers:array<string,string>, body:string}
 */
function http_call(string $method, string $url, array $headers = [], ?string $body = null, float $timeout = 6.0): array
{
    $lines = [];
    foreach ($headers as $k => $v) {
        $lines[] = "$k: $v";
    }
    $ctx = stream_context_create(['http' => [
        'method'        => $method,
        'header'        => implode("\r\n", $lines),
        'content'       => $body ?? '',
        'timeout'       => $timeout,
        'ignore_errors' => true,   // devolve o corpo também em 4xx/5xx
    ]]);

    $raw = @file_get_contents($url, false, $ctx);
    $resp = $http_response_header ?? [];
    if ($raw === false || $resp === []) {
        return ['status' => 0, 'headers' => [], 'body' => ''];
    }

    $status = 0;
    $out = [];
    foreach ($resp as $line) {
        if (preg_match('#^HTTP/\S+\s+(\d{3})#', $line, $m)) {
            $status = (int) $m[1];       // o último vence (redirecionamentos)
            $out = [];
        } elseif (str_contains($line, ':')) {
            [$k, $v] = explode(':', $line, 2);
            $out[strtolower(trim($k))] = trim($v);
        }
    }
    return ['status' => $status, 'headers' => $out, 'body' => $raw];
}
