<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/logo-light.svg">
  <img alt="Migrivex" src="assets/brand/v2/logo-light.svg" width="320">
</picture>

**Entenda antes de alterar.**

Inteligencia local PostgreSQL para desenvolvedores e agentes de IA.



<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/hero-light.svg">
  <img alt="Arquitetura do Migrivex: migrations alimentam seis motores que sustentam uma API Python, uma CLI e um servidor MCP" src="assets/design-v3/hero-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/metrics-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/metrics-light.svg">
  <img alt="Metricas verificadas da v0.2.0: 2.226 verificacoes, 6 motores, 12 ferramentas MCP, 2.060 testes unitarios, 261 condicoes SQLSTATE e 0 findings Medium/High do Bandit" src="assets/brand/v2/metrics-light.svg" width="100%">
</picture>
</div>

<!-- MIGRIVEX-NAV-START -->
<div align="center">

[English](README.md) / **Português**

[Visao geral](#visao-geral) &nbsp;·&nbsp; [Arquitetura](#arquitetura) &nbsp;·&nbsp; [Primeiros passos](#primeiros-passos) &nbsp;·&nbsp; [Integracao MCP](#integracao-mcp) &nbsp;·&nbsp; [Seguranca](#seguranca) &nbsp;·&nbsp; [Documentacao](docs/README.md)

</div>
<!-- MIGRIVEX-NAV-END -->


---

## Visao geral

Agentes de inteligencia artificial nao deveriam precisar redescobrir toda a estrutura de um banco de dados a cada investigacao.

O Migrivex analisa migrations PostgreSQL e fornece contexto estruturado sobre objetos, dependencias, declaracoes de seguranca e erros SQL.

A ferramenta foi desenvolvida para reduzir investigacoes repetitivas sem executar comandos no banco de dados.

## Demonstracao

![Demonstracao de terminal do Migrivex com os seis motores](assets/demos/terminal.gif)

Cada um dos seis motores sobre o projeto sintetico Demo Shop, usando a CLI
real do `migrivex` e sua saida capturada. Nenhum SQL e executado e nenhum
banco e acessado.

## Funcionalidades

Seis motores estaticos. Cada um le migrations e retorna evidencias; nenhum
executa SQL nem acessa um banco.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-01-ast-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-01-ast-light.svg">
  <img alt="PostgreSQL AST: fatos estruturais com evidencia de arquivo, linha e offset" src="assets/design-v3/engine-01-ast-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-02-graph-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-02-graph-light.svg">
  <img alt="Dependency Graph: arestas tipadas, geracoes e impacto" src="assets/design-v3/engine-02-graph-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-03-security-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-03-security-light.svg">
  <img alt="Security Intelligence: roles declarados, policies RLS e eventos de privilegio" src="assets/design-v3/engine-03-security-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-04-preflight-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-04-preflight-light.svg">
  <img alt="Migration Preflight: uma operacao candidata e seu impacto declarado" src="assets/design-v3/engine-04-preflight-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-05-context-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-05-context-light.svg">
  <img alt="Context Optimizer: selecao, compressao e um orcamento de tokens verificado" src="assets/design-v3/engine-05-context-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/engine-06-error-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/engine-06-error-light.svg">
  <img alt="Error Intelligence: condicao reportada, hipoteses limitadas e evidencia validada" src="assets/design-v3/engine-06-error-light.svg" width="100%">
</picture>

Modulos de apoio — Project Resolver, Error Memory, Incremental Cache e Docker
Doctor — adicionam descoberta, historico, reuso e diagnostico de
infraestrutura apenas em leitura.

### PostgreSQL AST V2

- Localizacao das instrucoes obtida pelo lexer real do SQL, nao pelo offset
  do parser que inclui trivia. Comentarios, linhas vazias, comentarios de
  bloco aninhados, BOM, CRLF e caracteres multibyte sao tratados
  explicitamente.
- Extracao estrutural de tabelas, colunas, chaves primarias, chaves
  estrangeiras, constraints unique e check, indices (incluindo indices de
  expressao), views, materialized views, funcoes, procedures, triggers,
  sequences, enums, extensions, policies, schemas, ALTER TABLE e DROP.
- Construcoes nao suportadas sao reportadas com `coverage: "limited"` em vez
  de serem omitidas silenciosamente.
- Cada objeto carrega evidencia: arquivo, linha, coluna, offset no codigo
  fonte, tipo de instrucao, tipo de objeto e origem da localizacao.

## Arquitetura

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/design-v3/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/design-v3/architecture-light.svg">
  <img alt="Arquitetura do Migrivex: migrations alimentam seis motores estaticos que sustentam uma API Python, uma CLI e um servidor MCP" src="assets/design-v3/architecture-light.svg" width="100%">
</picture>

Cada interface seleciona os motores de que precisa. Nenhuma requisicao executa
os seis motores obrigatoriamente; uma requisicao sem relatorios anteriores
apenas reporta a fonte ausente como lacuna de cobertura.

## Dependencias

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/dependency-graph-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture/dependency-graph-light.svg">
  <img alt="Migrivex PostgreSQL dependency graph" src="assets/architecture/dependency-graph-light.svg" width="100%">
</picture>

O grafo representa declaracoes encontradas nas migrations, nao o estado atual de um banco de dados em producao.

Veja [docs/architecture/dependency-graph-v2.md](docs/architecture/dependency-graph-v2.md)
para o modelo, a matriz de rastreabilidade PostgreSQL/NetworkX e a
complexidade medida.

### Security Intelligence V2

O motor Security Intelligence V2 faz revisao estatica de configuracao de
seguranca *declarada* nas migrations historicas:

- **Security State Core** — identidades explicitas de objetos, controle de
  geracoes e tratamento conservador de migrations incompletas.
- **Authorization Core** — declaracoes e atributos de roles, memberships,
  privilegios de objeto e de coluna, privilegios padrao.
- **RLS Semantic Core** — ciclo de vida de policies, classificacao de
  comando/modo e composicao limitada de predicados.
- **Cores de objeto, Supabase e mudancas** — atributos de seguranca de
  funcoes e views, declaracoes especificas de Supabase e transicoes
  relevantes de seguranca entre estados de migration.
- **Contratos de diagnostico, validacao e evidencia** — identificadores
  estaveis de regra, serializacao limitada e proveniencia por atributo.

Nunca executa SQL e nunca verifica permissoes efetivas em um banco real.
Consulte [Seguranca](#seguranca) e
[docs/security-v2/LIMITATIONS.md](docs/security-v2/LIMITATIONS.md).

## Primeiros passos

Instalacao a partir de wheel ou checkout:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install .
    .\.venv\Scripts\migrivex.exe selftest

A partir do checkout sem instalar:

    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe -m sql_toolkit selftest

O comando oficial e `migrivex`. A sintaxe original de subcomandos foi mantida:

    migrivex project   --project examples/demo-shop
    migrivex ast       --project examples/demo-shop
    migrivex graph     --project examples/demo-shop
    migrivex index     --project examples/demo-shop
    migrivex inspect   orders --project examples/demo-shop
    migrivex diagnose  --sqlstate 42P01 --target orders --project examples/demo-shop
    migrivex security  orders --project examples/demo-shop
    migrivex preflight --project examples/demo-shop --file supabase/migrations/0001_initial.sql
    migrivex preflight-v2 --project . --candidate migrations/0003_change.sql
    migrivex memory    init --project examples/demo-shop
    migrivex doctor

O servidor MCP e exposto como `migrivex-mcp --project <caminho>` (ou
`migrivex mcp --project <caminho>`).

Os dados em tempo de execucao (cache incremental e memoria de investigacoes)
ficam em um diretorio de dados do usuario, nunca dentro do pacote instalado:

| Plataforma | Local |
| --- | --- |
| Windows | `%LOCALAPPDATA%\migrivex` |
| Linux / macOS | `$XDG_DATA_HOME/migrivex` (padrao `~/.local/share/migrivex`) |

Use `MIGRIVEX_DATA_DIR` para sobrescrever o diretorio base.

## Integracao MCP

![Integracao MCP](assets/demos/mcp-integration.gif)

> Demonstracao historica gravada antes do PostgreSQL AST V2. A animacao ainda
> mostra as seis ferramentas, mas tempos e tamanhos de payload sao anteriores
> ao motor atual.

Ferramentas disponiveis:

- project_summary
- inspect_context
- diagnose_error
- search_dependencies
- inspect_security
- preflight_migration
- inspect_impact — dependentes potenciais de um objeto a partir das
  migrations historicas (`target`, `depth` e `limit` opcionais)
- inspect_cycles — ciclos de dependencia (SCCs) no projeto
- inspect_security_v2 — configuracao de seguranca declarada e mudancas
  historicas (`profile` e `limit` opcionais)
- inspect_preflight_v2 — preflight estatico consolidado sobre o historico
  declarado e um candidato (`candidate`, `postgres_version` e `limit`
  opcionais)
- inspect_context_v3 — contexto limitado e verificado para uma consulta
  (`query`, `token_budget` e `use_cache` opcionais)
- diagnose_error_v2 — diagnostico estatico de um erro sobre o projeto
  autorizado (`sqlstate`, `message` e `target`)

### `inspect_security_v2`

A ferramenta revisa a configuracao de seguranca *declarada* — atributos de
roles, privilegios de objeto e coluna, ciclo de vida de policies RLS,
atributos de seguranca de funcoes/views e declaracoes especificas de
Supabase — alem das mudancas historicas feitas pelas migrations.

Parametros:

| Nome | Tipo | Significado |
| --- | --- | --- |
| `profile` | string | Perfil de ambiente declarado: `unknown`, `postgresql`, `supabase_managed` ou `supabase_self_hosted`. Padrao `unknown`. |
| `limit` | inteiro | Maximo de achados retornados, `1..1000`. Padrao `100`. |

Exemplo (requisicao de cliente MCP):

    {"name": "inspect_security_v2",
     "arguments": {"profile": "supabase_managed", "limit": 50}}

A resposta sempre declara `scope: "historical_migrations"` e o estado de
cobertura parcial. Nunca afirma verificar permissoes efetivas em um banco
real.

**Cobertura parcial.** Quando um limite de parse, bytes, arquivos ou
declaracoes interrompe a analise, a resposta e marcada como `truncated`
com `reasons` explicitas (por exemplo `byte_limit`, `file_limit`,
`edge_limit`). Um resultado truncado nunca e apresentado como completo.

As doze ferramentas foram exercitadas via transporte stdio.

## Validacao tecnica

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/metrics-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/metrics-light.svg">
  <img alt="Metricas verificadas da v0.2.0: 2.226 verificacoes, 6 motores, 12 ferramentas MCP, 2.060 testes unitarios, 261 condicoes SQLSTATE e 0 findings Medium/High do Bandit" src="assets/brand/v2/metrics-light.svg" width="100%">
</picture>

`scripts/benchmark_migrivex_v2.py` mede cada motor e o pipeline integrado
localmente; o numero integrado e medido diretamente, nao somado a partir de
execucoes isoladas. Metricas de tokens e latencia sao locais e indicativas,
nao uma garantia entre maquinas.

Resultados historicos (pre-V2, mantidos por rastreabilidade):

Resultados registrados no ambiente de desenvolvimento:

- **2.226 verificacoes automatizadas aprovadas.**
  - 103 selftests dos motores (`migrivex selftest`).
  - 63 testes de protocolo MCP via transporte stdio, cobrindo as doze
    ferramentas (incluindo `inspect_impact`, `inspect_cycles`,
    `inspect_security_v2`, `inspect_preflight_v2`, `inspect_context_v3` e
    `diagnose_error_v2`) com consistencia, limites de resposta, rejeicao de
    caminhos e garantias de nao alegar estado real.
  - 2.060 testes `unittest`: localizacao, cobertura estrutural,
    invalidacao de cache, suite de regressao, empacotamento/isolamento de
    caminhos, testes do Dependency Graph V2, hardening (auditorias C01-C09,
    H01-H09 e bloqueadores F01-F08, R01-R04), as suites do Security
    Intelligence V2, 128 testes do Migration Preflight V2 (diagnosticos,
    orquestracao, limites e CLI/MCP) 84 testes de inteligencia de tarefas do
    Context Optimizer V3, 80 testes de relevancia e ranking (BM25,
    PageRank personalizado, RRF, correspondencia exata, integracao) e 60
    testes de grafo de contexto (direcao, profundidade, caminhos, orcamento,
    ciclos, contexto obrigatorio e regressoes da auditoria do Core 02), 68
    testes de compressao semantica (fatos, modos, deduplicacao, perdas,
    evidencias e metricas em bytes), 58 testes de orcamento de tokens
    (modos de contagem, aritmetica de reservas, selecao, verificacao) e 42
    testes de preservacao de evidencias (registro, proveniencia, verificacao
    de requisitos, atribuicao de perdas, preservacao de conflitos,
    integridade de referencias) e 59 testes de cache e recuperacao
    (fingerprints, store atomico, invalidacao, recuperacao de corrupcao,
    paginacao, cursores obsoletos, equivalencia cold/warm) e 29 testes de
    montagem de contexto (orquestracao, contrato JSON, serializacao,
    equivalencia cold/warm, tokenizador indisponivel), 105 testes de Error
    Intelligence V2 (Cores 01-06), 84 testes (Cores 07-08) e 13 testes de
    integracao entre motores.
- 12 ferramentas MCP, exercitadas via transporte stdio.
- Cache incremental no schema V2 com invalidacao explicita.
- Limites de contexto em caracteres validados.
- Nenhum comando PostgreSQL executado durante a analise.

Benchmarks comparativos de tokens e latencia ainda estao pendentes e nao sao
alegados.

## Seguranca

O Migrivex realiza analise estatica de migrations SQL.

Nao executa comandos PostgreSQL nem aplica correcoes automaticamente.

O cache e o historico de investigacoes sao gravados no diretorio de dados do
usuario descrito em [Primeiros passos](#primeiros-passos).

Declaracoes historicas nao comprovam permissoes efetivas.

Uma migration sem alertas nao possui garantia de execucao segura.

O Migrivex nao garante a seguranca de um banco de dados. Ele analisa apenas
o texto SQL presente nos arquivos de migration.

- Nunca executa SQL e nunca abre conexao com um banco.
- Nunca verifica permissoes efetivas, aplicacao de RLS, heranca de roles ou
  comportamento de `BYPASSRLS` em um servidor real.
- Privilegios e policies sao reportados como *declarados* nas migrations,
  nao como *efetivos* em nenhum banco em execucao.
- Expressoes complexas de policy nao sao avaliadas; apenas uma
  classificacao limitada e conservadora e tentada.
- A cobertura e parcial por design: comandos nao suportados sao expostos, e
  a reconstrucao historica incompleta e reportada.

Consulte [docs/security-v2/LIMITATIONS.md](docs/security-v2/LIMITATIONS.md)
para a lista completa de limitacoes semanticas e de recursos.

Consulte [SECURITY.md](SECURITY.md) para o modelo de ameacas e riscos residuais.

## Status

O Migrivex 0.2.0 e uma versao inicial de desenvolvimento. Ela contem seis
motores estaticos integrados: PostgreSQL AST V2, Dependency Graph V2, Security
Intelligence V2, Migration Preflight V2, Context Optimizer V3 e Error
Intelligence V2.

- Apenas analise estatica; nenhum SQL e executado e nenhum banco e acessado.
- A cobertura e ampla, mas nao exaustiva (ver objetos `coverage: "limited"`).
- Benchmarks de tokens e latencia ainda nao sao reproduziveis.
- Distribuido sob a Apache License 2.0 (ver [LICENSE](LICENSE)). Dependencias
  de terceiros mantem suas proprias licencas; ver
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

<div align="center">

**Menos investigacao repetitiva. Mais entendimento.**

Migrivex

</div>
