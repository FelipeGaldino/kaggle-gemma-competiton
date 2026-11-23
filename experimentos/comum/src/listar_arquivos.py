#!/usr/bin/env python3
"""Lista todos os arquivos do dataset da competicao no Kaggle."""
import json
import subprocess
import sys

BASE = "https://www.kaggle.com/api/v1/competitions/data/list/gemma-4-developer-agent"
TOKEN = subprocess.run(
    ["kaggle", "auth", "print-access-token"],
    capture_output=True, text=True,
).stdout.strip().splitlines()[-1]

todos = []
token = ""
while True:
    url = BASE + (f"?pageToken={token}" if token else "")
    out = subprocess.run(
        ["curl", "-s", "-H", f"Authorization: Bearer {TOKEN}", url],
        capture_output=True, text=True,
    ).stdout
    d = json.loads(out)
    todos.extend(d.get("files", []))
    token = d.get("nextPageTokenNullable") or ""
    if not token:
        break

with open(sys.argv[1] if len(sys.argv) > 1 else "experimentos/comum/artefatos/lista_arquivos.json", "w") as f:
    json.dump(todos, f, indent=1)

por_pasta = {}
for f in todos:
    pasta = f["name"].split("/")[0] if "/" in f["name"] else "(raiz)"
    por_pasta[pasta] = por_pasta.get(pasta, [0, 0])
    por_pasta[pasta][0] += 1
    por_pasta[pasta][1] += f["totalBytes"]

print(f"{len(todos)} arquivos no total:")
for pasta, (n, b) in sorted(por_pasta.items()):
    print(f"  {pasta:20s} {n:4d} arquivos  {b/1e9:8.2f} GB")
