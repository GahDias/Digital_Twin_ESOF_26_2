<?php
declare(strict_types=1);

require_once __DIR__ . '/http.php';

/**
 * Vocabulários controlados do G1 (ADR-010: o G5 consome código + rótulo, nunca textos fixos).
 * Fonte principal: GET {G1}/vocabularios/{nome}. Reserva: schemas/vocab/*.json local.
 *
 * @return array{vocab: array<string, list<array{codigo:string,rotulo:string,definicao?:string}>>, origem: string}
 */
function carregar_vocabularios(array $cfg): array
{
    $nomes = ['categoriaUso', 'categoriaPontoDeInteresse', 'classeVia', 'revestimento', 'coberturaVegetal', 'situacao'];
    $vocab = [];
    $origens = [];

    foreach ($nomes as $nome) {
        $termos = null;

        $r = http_call('GET', $cfg['services']['g1'] . '/vocabularios/' . $nome, ['Accept' => 'application/json'], null, 2.0);
        if ($r['status'] === 200) {
            $json = json_decode($r['body'], true);
            if (is_array($json['termos'] ?? null)) {
                $termos = $json['termos'];
                $origens['g1'] = true;
            }
        }

        if ($termos === null) {
            $arquivo = __DIR__ . '/../schemas/vocab/' . $nome . '.json';
            if (is_file($arquivo)) {
                $json = json_decode((string) file_get_contents($arquivo), true);
                if (is_array($json['termos'] ?? null)) {
                    $termos = $json['termos'];
                    $origens['arquivo'] = true;
                }
            }
        }

        $vocab[$nome] = array_map(
            static fn (array $t): array => [
                'codigo'   => (string) $t['codigo'],
                'rotulo'   => (string) $t['rotulo'],
                'definicao' => (string) ($t['definicao'] ?? ''),
            ],
            $termos ?? []
        );
    }

    $origem = isset($origens['g1']) ? 'G1' : (isset($origens['arquivo']) ? 'arquivo local' : 'indisponível');
    return ['vocab' => $vocab, 'origem' => $origem];
}
