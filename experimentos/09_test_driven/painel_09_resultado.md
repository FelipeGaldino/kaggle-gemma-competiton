# Painel 09 — agente test-driven, juiz honesto (28/11)

Mesmas 19 tarefas do gate de 24/11 · modelo glm-5.3-flash · 8 voltas/tarefa

| tarefa | painel antigo (v6 cego, juiz doente) | painel 09 (test-driven, juiz honesto) | voltas | custo US$ |
|---|---|---|---|---|
| requests_6592 | ✓ | ✓ | 5 | 0.0010 |
| requests_6629 | ✓ | ✓ | 7 | 0.0015 |
| requests_7309 | ✓ | ✗ **−** | 8 | 0.0026 |
| requests_7205 | ✓ | ✓ | 7 | 0.0075 |
| requests_6589 | ✗ | ✓ **+** | 8 | 0.0022 |
| requests_6644 | ✓ | ✗ **−** | 8 | 0.0027 |
| requests_6757 | ✗ | ✗ | 8 | 0.0049 |
| requests_7315 | ✓ | ✗ **−** | 8 | 0.0021 |
| requests_7328 | ✗ | ✗ | 8 | 0.0048 |
| requests_7427 | ✓ | ✓ | 7 | 0.0019 |
| requests_7433 | ✗ | ✓ **+** | 7 | 0.0014 |
| requests_7502 | ✗ | ✗ | 8 | 0.0027 |
| requests_7505 | ✗ | ✓ **+** | 8 | 0.0056 |
| httpx_3672 | ✓ | ✗ **−** | 8 | 0.0057 |
| rich_3064 | ✓ | ✗ **−** | 8 | 0.0038 |
| rich_3469 | ✗ | ✗ | 8 | 0.0052 |
| rich_3772 | ✗ | ✗ | 8 | 0.0095 |
| fastapi_12942 | ✗ | ✗ | 8 | 0.0048 |
| fastapi_5077 | ✗ | ✗ | 8 | 0.0047 |

**Antigo: 9/19 · Painel 09: 7/19** · custo total US$0.0746

Resolvidas: requests_6589, requests_6592, requests_6629, requests_7205, requests_7427, requests_7433, requests_7505

Comparações com delta pequeno continuam sujeitas ao ruído do modelo (±2-3 tarefas no scorer real; aqui, 1 tarefa = 5,3 p.p. do painel).