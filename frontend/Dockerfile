# Интерфейс и Nginx в одном образе: Node нужен только для сборки,
# в итоговый образ попадают готовые файлы и конфиг.
FROM node:26-alpine AS build

WORKDIR /app

# Сначала только зависимости: при правке кода этот слой берётся из кэша.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build-only

FROM nginx:alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
