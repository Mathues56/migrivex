<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/logo-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/logo-light.svg">
  <img alt="Migrivex" src="assets/brand/v2/logo-light.svg" width="320">
</picture>

**Entenda antes de alterar.**

Inteligencia local PostgreSQL para desenvolvedores e agentes de IA.



<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/v2/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/brand/v2/hero-light.svg">
  <img alt="Migrivex architecture and verified checks" src="assets/brand/v2/hero-light.svg" width="100%">
</picture>
</div>

<!-- MIGRIVEX-NAV-START -->
<div align="center">

[English](README.md) / **PortuguÃªs**

[Visao geral](#visao-geral) &nbsp;Â·&nbsp; [Arquitetura](#arquitetura) &nbsp;Â·&nbsp; [Primeiros passos](#primeiros-passos) &nbsp;Â·&nbsp; [Integracao MCP](#integracao-mcp) &nbsp;Â·&nbsp; [Seguranca](#seguranca)

</div>
<!-- MIGRIVEX-NAV-END -->


---

## Visao geral

Agentes de inteligencia artificial nao deveriam precisar redescobrir toda a estrutura de um banco de dados a cada investigacao.

O Migrivex analisa migrations PostgreSQL e fornece contexto estruturado sobre objetos, dependencias, declaracoes de seguranca e erros SQL.

A ferramenta foi desenvolvida para reduzir investigacoes repetitivas sem executar comandos no banco de dados.

## Demonstracao

![Terminal](assets/demos/terminal.gif)

> Demonstracao historica. Gravada antes do PostgreSQL AST V2 e do Source
> Location Intelligence; as metricas exibidas na animacao estao desatualizadas.
> Consulte [Validacao tecnica](#validacao-tecnica) para os numeros atuais.

## Funcionalidades




| Motor | Responsabilidade |
| --- | --- |
| Project Resolver | Descoberta de migrations |
| PostgreSQL AST | Analise estrutural de SQL (V2) |
| Source Location Intelligence | Linha, coluna e offset verificados pelo parser |
| Dependency Graph | Relacionamentos entre objetos |
| Context Optimizer | Contexto com limite de caracteres |
| Error Intelligence | Classificacao de erros SQLSTATE |
| Security Engine | Analise de declaracoes de seguranca |
| Error Memory | Historico local de investigacoes |
| Incremental Cache | Reutilizacao de analises (schema V2) |
| Migration Preflight | Inspecao estatica de riscos |
| Docker Doctor | Diagnostico de infraestrutura |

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
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/system-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture/system-light.svg">
  <img alt="Migrivex architecture" src="assets/architecture/system-light.svg" width="100%">
</picture>

## Dependencias

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/architecture/dependency-graph-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/architecture/dependency-graph-light.svg">
  <img alt="Migrivex PostgreSQL dependency graph" src="assets/architecture/dependency-graph-light.svg" width="100%">
</picture>

O grafo representa declaracoes encontradas nas migrations, nao o estado atual de um banco de dados em producao.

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

As seis ferramentas foram testadas com Claude Code e DeepSeek.

## Validacao tecnica

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/benchmarks/performance-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/benchmarks/performance-light.svg">
  <img alt="Migrivex engineering validation: 156 checks passed" src="assets/benchmarks/performance-light.svg" width="100%">
</picture>

> Demonstracao historica. Este grafico foi gerado antes do PostgreSQL AST V2
> e do Source Location Intelligence. E mantido por rastreabilidade, nao como
> benchmark atual.

Resultados registrados no ambiente de desenvolvimento:

- **156 verificacoes automatizadas aprovadas.**
  - 93 selftests dos motores (`migrivex selftest`).
  - 11 testes de protocolo MCP.
  - 52 testes `unittest`: localizacao, cobertura estrutural, invalidacao de
    cache, suite de regressao e 7 testes de empacotamento/instalacao isolada
    e isolamento de caminhos adicionados para o release 0.1.0.
- 6 ferramentas MCP, exercitadas via transporte stdio.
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

Consulte [SECURITY.md](SECURITY.md) para o modelo de ameacas e riscos residuais.

## Status

O Migrivex 0.1.0 e uma versao inicial de desenvolvimento.

- Apenas analise estatica; nenhum SQL e executado e nenhum banco e acessado.
- A cobertura e ampla, mas nao exaustiva (ver objetos `coverage: "limited"`).
- Benchmarks de tokens e latencia ainda nao sao reproduziveis.
- Uma licenca de projeto ainda nao foi adicionada; o titular dos direitos
  autorais deve confirma-la antes da definicao final dos termos de
  distribuicao.

---

<div align="center">

**Menos investigacao repetitiva. Mais entendimento.**

Migrivex

</div>
