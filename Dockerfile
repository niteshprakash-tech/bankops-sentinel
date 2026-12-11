FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY bankops ./bankops
RUN pip install --no-cache-dir .
EXPOSE 9108
CMD ["bankops", "serve", "--interval", "30"]
