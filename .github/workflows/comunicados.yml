name: Atualizar radar de comunicados

on:
  schedule:
    - cron: '40 10,16,22 * * *'   # 7h40, 13h40 e 19h40 (Brasília); a CVM atualiza os dados 1x por dia
  workflow_dispatch:               # permite rodar na hora pelo botão "Run workflow"

permissions:
  contents: write

concurrency:
  group: dados-investtale
  cancel-in-progress: false

jobs:
  atualizar:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: insiders
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - name: Gerar dados/comunicados.json
        run: python comunicados.py dados

      - name: Salvar no repositório (se mudou)
        run: |
          git config user.name "investtale-bot"
          git config user.email "actions@users.noreply.github.com"
          git add dados/comunicados.json
          git diff --cached --quiet || git commit -m "Atualiza comunicados $(date -u '+%Y-%m-%d %H:%M')"
          git pull --rebase
          git push
