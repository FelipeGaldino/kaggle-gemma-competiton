#!/bin/bash
# Baixa todos os arquivos da competicao (menos snapshots/) via CLI oficial.
set -u
cd "$(dirname "$0")/.."
export KAGGLE_API_TOKEN=$(kaggle auth print-access-token 2>/dev/null | tail -1)

python3 - <<'EOF' > /tmp/lista_baixar.txt
import json
arquivos = json.load(open("artefatos/lista_arquivos.json"))
for f in arquivos:
    if f["name"].startswith("snapshots/"):
        continue
    print(f["name"])
EOF

total=$(wc -l < /tmp/lista_baixar.txt | tr -d ' ')
i=0
falhas=""
while IFS= read -r nome; do
  i=$((i+1))
  destino="dados/$(dirname "$nome")"
  mkdir -p "$destino"
  tamanho=$(python3 -c "
import json
a=json.load(open('artefatos/lista_arquivos.json'))
print([f['totalBytes'] for f in a if f['name']=='$nome'][0])")
  final="dados/$nome"
  if [ -f "$final" ] && [ "$(stat -f%z "$final")" = "$tamanho" ]; then
    continue
  fi
  rm -f "$final"
  if ! kaggle competitions download gemma-4-developer-agent -f "$nome" -p "$destino" --quiet 2>/dev/null; then
    # o CLI salva com o basename; corrigir para a estrutura original
    base=$(basename "$nome")
    if [ -f "$destino/$base" ]; then mv "$destino/$base" "$final"; fi
  fi
  if [ -f "$final" ] && [ "$(stat -f%z "$final")" = "$tamanho" ]; then
    echo "[$i/$total] ok $nome"
  else
    echo "[$i/$total] FALHOU $nome"
    falhas="$falhas $nome"
    sleep 2
  fi
  sleep 0.5
done < /tmp/lista_baixar.txt

echo "=== RESUMO ==="
if [ -n "$falhas" ]; then
  echo "falharam:$falhas"
else
  echo "tudo baixado com sucesso"
fi