# Interface web espacial (G5) — PHP 8.3 + Twig + Bootstrap 5 + Leaflet
# ---------- Etapa 1: bibliotecas front-end (npm) ----------
FROM node:20-alpine AS assets
WORKDIR /app
COPY package.json ./
COPY scripts ./scripts
RUN npm install        # o postinstall copia tudo para /app/public/lib

# ---------- Etapa 2: bibliotecas PHP (Composer) ----------
FROM composer:2 AS deps
WORKDIR /app
COPY composer.json ./
RUN composer install --no-dev --optimize-autoloader --no-interaction

# ---------- Etapa 3: imagem final ----------
FROM php:8.3-cli-alpine
WORKDIR /app
COPY composer.json ./
COPY public ./public
COPY src ./src
COPY templates ./templates
COPY schemas/vocab ./schemas/vocab
COPY --from=deps /app/vendor ./vendor
COPY --from=assets /app/public/lib ./public/lib
EXPOSE 8080
# public/index.php também é o roteador: serve estáticos e encaminha /api/* aos serviços.
CMD ["php", "-S", "0.0.0.0:8080", "-t", "public", "public/index.php"]
