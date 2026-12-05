<?php
// Dados MOCK (simulando a resposta GeoJSON da API do Grupo 4)

return [
    'config' => [
        'center' => [-23.5475, -46.6520],
        'zoom'   => 17,
        'categories' => [
            ['key' => 'Edificacao',     'label' => 'Edificações',         'singular' => 'Edificação',         'color' => '#C8102E', 'icon' => 'bi-building'],
            ['key' => 'AreaVerde',      'label' => 'Áreas verdes',        'singular' => 'Área verde',         'color' => '#2E8B57', 'icon' => 'bi-tree'],
            ['key' => 'PontoInteresse', 'label' => 'Pontos de interesse', 'singular' => 'Ponto de interesse', 'color' => '#0066CC', 'icon' => 'bi-geo-alt'],
        ],
    ],
    'catalog' => [
        [
            'type' => 'Feature',
            'properties' => ['id' => 'GML-001', 'nome' => 'Prédio 31 - FCI / Computação', 'categoria' => 'Edificacao', 'pavimentos' => 5, 'status' => 'Aprovado'],
            'geometry' => ['type' => 'Polygon', 'coordinates' => [[[-46.6526, -23.5471], [-46.6521, -23.5471], [-46.6521, -23.5475], [-46.6526, -23.5475], [-46.6526, -23.5471]]]],
        ],
        [
            'type' => 'Feature',
            'properties' => ['id' => 'GML-002', 'nome' => 'Bosque / Área de Convivência', 'categoria' => 'AreaVerde', 'pavimentos' => 0, 'status' => 'Aprovado'],
            'geometry' => ['type' => 'Polygon', 'coordinates' => [[[-46.6518, -23.5476], [-46.6513, -23.5476], [-46.6513, -23.5480], [-46.6518, -23.5480], [-46.6518, -23.5476]]]],
        ],
        [
            'type' => 'Feature',
            'properties' => ['id' => 'GML-003', 'nome' => 'Auditório Ruy Barbosa', 'categoria' => 'PontoInteresse', 'pavimentos' => 2, 'status' => 'Aprovado'],
            'geometry' => ['type' => 'Point', 'coordinates' => [-46.6528, -23.5482]],
        ],
    ],
];
