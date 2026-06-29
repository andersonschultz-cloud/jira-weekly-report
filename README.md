# Weekly Ops Report — Infra Core & Crédito

One-page executivo automatizado com dados do Jira, publicado via GitHub Pages.

---

## Arquitetura

```
GitHub Actions (agendado)
       │
       ▼
scripts/fetch_jira.py ──► data/report.json (commit automático)
                                │
                                ▼
                    GitHub Pages serve index.html
                    que lê report.json (fetch local)
```

O token do Jira **nunca fica exposto no browser** — fica nos GitHub Secrets e só é usado no runner do Actions.

---

## Estrutura de pastas

```
jira-weekly-report/
├── .github/
│   └── workflows/
│       └── fetch-jira.yml      ← GitHub Actions: agendamento
├── data/
│   └── report.json             ← gerado automaticamente (não editar)
├── scripts/
│   └── fetch_jira.py           ← script Python que busca o Jira
├── index.html                  ← frontend (one-page executivo)
└── README.md
```

---

## Deploy passo a passo

### 1. Fork / clone o repositório

```bash
git clone https://github.com/seu-usuario/jira-weekly-report.git
cd jira-weekly-report
```

### 2. Configurar GitHub Secrets

Acesse: **Settings → Secrets and variables → Actions → New repository secret**

| Secret          | Valor                                          |
|-----------------|------------------------------------------------|
| `JIRA_BASE_URL` | `https://jira.suaempresa.com.br`              |
| `JIRA_USER`     | `seu.email@sicredi.com.br`                    |
| `JIRA_TOKEN`    | Token pessoal gerado no Jira (veja abaixo)    |
| `JIRA_COMPONENT`| `infraestrutura - aplicações core e crédito`  |

#### Como gerar o token no Jira 10.3.x
1. Jira → avatar (canto superior direito) → **Profile → Personal Access Tokens**
2. Clique em **Create token**
3. Nome: `github-report`, sem expiração (ou 1 ano)
4. Copie o token gerado — você só verá uma vez

### 3. Habilitar GitHub Pages

**Settings → Pages → Source → Deploy from a branch → main / (root)**

### 4. Rodar o workflow pela primeira vez (manual)

**Actions → Fetch Jira & Publish Report → Run workflow**

Após ~30 segundos, o `data/report.json` será commitado e o Pages publicado.

### 5. Acessar o relatório

```
https://seu-usuario.github.io/jira-weekly-report/
```

---

## Agendamento padrão

O workflow roda automaticamente:
- **Sexta-feira às 17h BRT** (antes do fim de expediente)
- **Segunda-feira às 08h BRT** (antes da reunião)

Para alterar, edite o `cron` em `.github/workflows/fetch-jira.yml`.

---

## Rodar localmente

```bash
# Instalar dependências (nenhuma externa — só stdlib Python)
python --version  # Python 3.8+ é suficiente

# Configurar variáveis
export JIRA_BASE_URL="https://jira.suaempresa.com.br"
export JIRA_USER="seu.email@sicredi.com.br"
export JIRA_TOKEN="seu-token-aqui"
export JIRA_COMPONENT="infraestrutura - aplicações core e crédito"

# Gerar report.json
python scripts/fetch_jira.py

# Servir localmente (necessário por causa do fetch CORS)
python -m http.server 8080
# Abrir: http://localhost:8080
```

---

## Exemplo de chamada à API REST do Jira 10.3.12

```bash
curl -u "email@empresa.com:SEU_TOKEN" \
  -H "Accept: application/json" \
  "https://jira.suaempresa.com.br/rest/api/2/search?\
jql=component%3D%22infraestrutura%20-%20aplica%C3%A7%C3%B5es%20core%20e%20cr%C3%A9dito%22%20AND%20created%20>%3D%20-7d\
&maxResults=50\
&fields=summary,status,priority,issuetype,assignee,created"
```

### Resposta tratada (exemplo)

```json
{
  "total": 12,
  "issues": [
    {
      "key": "INFRA-1042",
      "fields": {
        "summary": "Indisponibilidade intermitente no serviço de crédito",
        "status": { "name": "Em andamento", "statusCategory": { "name": "In Progress" } },
        "priority": { "name": "Highest" },
        "issuetype": { "name": "Incident" },
        "assignee": { "displayName": "Carlos Schlabitz" },
        "created": "2025-01-13T08:15:00.000+0000"
      }
    }
  ]
}
```

---

## Integração com Confluence (opcional)

Adicione este step ao final do workflow para publicar automaticamente:

```yaml
- name: Publicar no Confluence
  env:
    CONFLUENCE_URL:   ${{ secrets.CONFLUENCE_URL }}
    CONFLUENCE_USER:  ${{ secrets.CONFLUENCE_USER }}
    CONFLUENCE_TOKEN: ${{ secrets.CONFLUENCE_TOKEN }}
    CONFLUENCE_PAGE_ID: ${{ secrets.CONFLUENCE_PAGE_ID }}
  run: |
    python scripts/publish_confluence.py
```

Crie `scripts/publish_confluence.py` com:

```python
import os, json, base64
from urllib.request import urlopen, Request
from urllib.parse import urlencode

BASE  = os.environ["CONFLUENCE_URL"]
USER  = os.environ["CONFLUENCE_USER"]
TOKEN = os.environ["CONFLUENCE_TOKEN"]
PAGE  = os.environ["CONFLUENCE_PAGE_ID"]

creds = base64.b64encode(f"{USER}:{TOKEN}".encode()).decode()
hdrs  = {"Authorization": f"Basic {creds}", "Content-Type": "application/json", "Accept": "application/json"}

# Busca versão atual
req  = Request(f"{BASE}/rest/api/content/{PAGE}?expand=version", headers=hdrs)
with urlopen(req) as r: meta = json.loads(r.read())
version = meta["version"]["number"] + 1
title   = meta["title"]

# Lê report.json e gera HTML para Confluence
with open("data/report.json") as f: d = json.load(f)
s = d["summary"]
body = f"""
<h2>KPIs da Semana</h2>
<table><tr><th>Métrica</th><th>Valor</th></tr>
<tr><td>Chamados na semana</td><td>{s['total_week']}</td></tr>
<tr><td>Resolvidos</td><td>{s['resolved_week']}</td></tr>
<tr><td>Em aberto</td><td>{s['open_total']}</td></tr>
<tr><td>Críticos abertos</td><td>{s['critical_open']}</td></tr>
</table>
<h2>Ações Recomendadas</h2>
<ul>{"".join(f"<li>{a}</li>" for a in d["recommended_actions"])}</ul>
<p><em>Gerado em {d["meta"]["generated_at"]}</em></p>
"""

payload = json.dumps({
    "version": {"number": version},
    "title": title,
    "type": "page",
    "body": {"storage": {"value": body, "representation": "storage"}}
}).encode()

req2 = Request(f"{BASE}/rest/api/content/{PAGE}", data=payload, headers=hdrs, method="PUT")
with urlopen(req2) as r: print("✅ Confluence atualizado:", r.status)
```

---

## Troubleshooting

| Sintoma | Causa provável | Solução |
|---|---|---|
| `HTTP 401` | Token inválido ou expirado | Gerar novo token no Jira |
| `HTTP 403` | Usuário sem permissão no componente | Solicitar acesso ao admin do Jira |
| `report.json` vazio | JQL sem resultados | Verificar nome exato do componente |
| CORS no browser | Tentativa de chamar Jira direto | Não faça isso — use o fluxo Actions |
| GitHub Pages 404 | Pages não habilitado | Settings → Pages → ativar |
