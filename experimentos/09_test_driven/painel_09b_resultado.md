# Painel 09 — agente test-driven, juiz honesto (28/11)

Mesmas 19 tarefas do gate de 24/11 · modelo glm-5.3-flash · 8 voltas/tarefa

| tarefa | painel antigo (v6 cego) | esta rodada (test-driven, juiz honesto) | voltas | custo US$ | verificou antes de entregar |
|---|---|---|---|---|---|
| requests_6592 | ✓ | ✓ | 6 | 0.0012 | sim |
| requests_6629 | ✓ | ✓ | 8 | 0.0021 | sim |
| requests_7309 | ✓ | ✓ | 9 | 0.0037 | sim |
| requests_7205 | ✓ | ✓ | 8 | 0.0029 | sim |
| requests_6589 | ✗ | ✓ **+** | 8 | 0.0023 | sim |
| requests_6644 | ✓ | ✗ **−** | 12 | 0.0032 | sim |
| requests_6757 | ✗ | ✗ | 11 | 0.0052 | não |
| requests_7315 | ✓ | ✓ | 12 | 0.0045 | sim |
| requests_7328 | ✗ | ✓ **+** | 9 | 0.0024 | sim |
| requests_7427 | ✓ | ✓ | 12 | 0.0120 | sim |
| requests_7433 | ✗ | ✓ **+** | 8 | 0.0018 | sim |
| requests_7502 | ✗ | ✗ | 12 | 0.0089 | não |
| requests_7505 | ✗ | ✓ **+** | 12 | 0.0065 | sim |
| httpx_3672 | ✓ | ✗ **−** | 12 | 0.0108 | não |
| rich_3064 | ✓ | ✗ **−** | 12 | 0.0063 | sim |
| rich_3469 | ✗ | ✗ | 12 | 0.0076 | não |
| rich_3772 | ✗ | ✗ | 12 | 0.0087 | não |
| fastapi_12942 | ✗ | ✗ | 12 | 0.0108 | não |
| fastapi_5077 | ✗ | ✗ | 12 | 0.0064 | sim |

**Antigo: 9/19 · Painel 09: 10/19** · custo total US$0.1073

Resolvidas: requests_6589, requests_6592, requests_6629, requests_7205, requests_7309, requests_7315, requests_7328, requests_7427, requests_7433, requests_7505

Comparações com delta pequeno continuam sujeitas ao ruído do modelo (±2-3 tarefas no scorer real; aqui, 1 tarefa = 5,3 p.p. do painel).