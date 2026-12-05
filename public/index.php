<?php
declare(strict_types=1);

// Roteador do servidor embutido: arquivos estáticos (assets, lib) são servidos direto.
$path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?: '/';
if (PHP_SAPI === 'cli-server' && $path !== '/' && $path !== '/index.php') {
    $arquivo = realpath(__DIR__ . $path);
    if ($arquivo !== false && is_file($arquivo) && str_starts_with($arquivo, realpath(__DIR__) . DIRECTORY_SEPARATOR)) {
        return false;
    }
}

require __DIR__ . '/../vendor/autoload.php';
require_once __DIR__ . '/../src/vocab.php';
require_once __DIR__ . '/../src/proxy.php';

use Twig\Environment;
use Twig\Loader\FilesystemLoader;

$cfg = require __DIR__ . '/../src/config.php';

// ---- API (proxy para G1/G3/G4) ----
if (str_starts_with($path, '/api/')) {
    tratar_api($cfg, $path);
    return;
}

if ($path !== '/' && $path !== '/index.php') {
    http_response_code(404);
    echo 'Não encontrado';
    return;
}

// ---- Página ----
$vocabularios = carregar_vocabularios($cfg);
$fallback = json_decode((string) file_get_contents(__DIR__ . '/../src/fallback.geojson'), true);

$twig = new Environment(new FilesystemLoader(__DIR__ . '/../templates'), [
    'cache'       => false,   // em produção: __DIR__ . '/../var/cache'
    'autoescape'  => 'html',
    'auto_reload' => true,
]);

// JSON seguro para embutir em <script> (escapa <, >, &, ' e ")
$appConfig = json_encode([
    'map'         => $cfg['map'],
    'types'       => $cfg['types'],
    'vocab'       => $vocabularios['vocab'],
    'vocabOrigem' => $vocabularios['origem'],
    'fallback'    => $fallback,
], JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT);

echo $twig->render('index.html.twig', [
    'page_title' => 'Gêmeo Digital Urbano - Campus Mackenzie',
    'types'      => $cfg['types'],
    'vocab'      => $vocabularios['vocab'],
    'app_config' => $appConfig,
]);
