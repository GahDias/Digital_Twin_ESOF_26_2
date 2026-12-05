<?php
declare(strict_types=1);

/**
 * Configuração do G5.
 *
 * Os tipos abaixo são os quatro do contrato v1.0.0 (Edificacao, Via, PontoDeInteresse, AreaVerde).
 * Rótulos de categorias/classes/situação NÃO ficam aqui: vêm dos vocabulários do G1 (ADR-010),
 * ver src/vocab.php.
 */

function env_or(string $name, string $default): string
{
    $v = getenv($name);
    return ($v === false || $v === '') ? $default : $v;
}

return [
    'services' => [
        'g1' => rtrim(env_or('G1_URL', 'http://localhost:8001'), '/'),
        'g3' => rtrim(env_or('G3_URL', 'http://localhost:8003'), '/'),
        'g4' => rtrim(env_or('G4_URL', 'http://localhost:8004'), '/'),
    ],
    // Tokens usados só no servidor (o navegador nunca os vê).
    'tokens' => [
        'g3' => env_or('G3_TOKEN', 'token-autor'),
        'g4' => env_or('G4_TOKEN', 'token-leitor'),
    ],
    'timeout' => (float) env_or('HTTP_TIMEOUT', '6'),
    'map' => [
        'center' => [-23.5475, -46.6520],
        'zoom'   => 17,
    ],
    'types' => [
        ['key' => 'Edificacao',       'label' => 'Edificações',         'singular' => 'Edificação',         'color' => '#C8102E', 'icon' => 'bi-building'],
        ['key' => 'Via',              'label' => 'Vias',                'singular' => 'Via',                'color' => '#E08A00', 'icon' => 'bi-signpost-split'],
        ['key' => 'AreaVerde',        'label' => 'Áreas verdes',        'singular' => 'Área verde',         'color' => '#2E8B57', 'icon' => 'bi-tree'],
        ['key' => 'PontoDeInteresse', 'label' => 'Pontos de interesse', 'singular' => 'Ponto de interesse', 'color' => '#0066CC', 'icon' => 'bi-geo-alt'],
    ],
];
