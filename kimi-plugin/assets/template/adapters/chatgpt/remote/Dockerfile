FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ARBORRELAY_ROOT=/data/worktree \
    ARBORRELAY_TEMPLATE_DIR=/app/template \
    ARBORRELAY_BIND_HOST=0.0.0.0 \
    ARBORRELAY_ALLOW_REMOTE_BIND=1 \
    PORT=8080

WORKDIR /app

COPY kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/governance.py /app/adapters/kimi/shared-workspace-governance/governance.py
COPY kimi-plugin/assets/template/adapters/kimi/shared-workspace-governance/visualization.py /app/adapters/kimi/shared-workspace-governance/visualization.py
COPY kimi-plugin/assets/template/adapters/chatgpt/remote_mcp_server.py /app/adapters/chatgpt/remote_mcp_server.py
COPY kimi-plugin/assets/template/ /app/template/

RUN useradd --system --uid 10001 --create-home worktree \
    && mkdir -p /data/worktree \
    && chown -R worktree:worktree /data

USER worktree
EXPOSE 8080

CMD ["python", "/app/adapters/chatgpt/remote_mcp_server.py"]
