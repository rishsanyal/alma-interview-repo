# Playwright ships browsers and their system dependencies in this image.
# Building them ourselves is ~1.5GB of apt packages we would get wrong.
FROM mcr.microsoft.com/playwright:v1.49.0-jammy

WORKDIR /e2e

COPY e2e/package.json e2e/package-lock.json* ./
RUN npm install

COPY e2e/ ./

CMD ["npx", "playwright", "test"]
