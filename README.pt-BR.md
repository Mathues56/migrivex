<div align="center">

<img src="assets/brand/logo.png" width="110" alt="Migrivex">

# Migrivex

**Entenda antes de alterar.**

Inteligencia local PostgreSQL para desenvolvedores e agentes de IA.

[English](README.md) | Portugues

</div>

---

## Visao geral

Agentes de inteligencia artificial nao deveriam precisar redescobrir toda a estrutura de um banco de dados a cada investigacao.

O Migrivex analisa migrations PostgreSQL e fornece contexto estruturado sobre objetos, dependencias, declaracoes de seguranca e erros SQL.

A ferramenta foi desenvolvida para reduzir investigacoes repetitivas sem executar comandos no banco de dados.

## Demonstracao

![Terminal](assets/demos/terminal.gif)

## Funcionalidades

| Motor | Responsabilidade |
| --- | --- |
| Project Resolver | Descoberta de migrations |
| PostgreSQL AST | Analise estrutural de SQL |
| Dependency Graph | Relacionamentos entre objetos |
| Context Optimizer | Contexto com limite de caracteres |
| Error Intelligence | Classificacao de erros SQLSTATE |
| Security Engine | Analise de declaracoes de seguranca |
| Error Memory | Historico local de investigacoes |
| Incremental Cache | Reutilizacao de analises |
| Migration Preflight | Inspecao estatica de riscos |
| Docker Doctor | Diagnostico de infraestrutura |

## Arquitetura

![Arquitetura](assets/architecture/system.svg)

## Dependencias

![Dependencias](assets/architecture/dependency-graph.svg)

O grafo representa declaracoes encontradas nas migrations, nao o estado atual de um banco de dados em producao.

## Primeiros passos

Ambiente de desenvolvimento Windows:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe src/sql_toolkit/cli.py selftest

## Integracao MCP

![Integracao MCP](assets/demos/mcp-integration.gif)

Ferramentas disponiveis:

- project_summary
- inspect_context
- diagnose_error
- search_dependencies
- inspect_security
- preflight_migration

As seis ferramentas foram testadas com Claude Code e DeepSeek.

## Validacao tecnica

![Validacao](assets/benchmarks/performance.svg)

Resultados registrados no ambiente de desenvolvimento:

- 104 verificacoes automatizadas aprovadas.
- 6 ferramentas MCP testadas.
- Cache incremental validado.
- Limites de contexto em caracteres validados.
- Nenhum comando PostgreSQL executado durante a analise.

Benchmarks comparativos de tokens e latencia ainda estao pendentes.

## Seguranca

O Migrivex realiza analise estatica de migrations SQL.

Nao executa comandos PostgreSQL nem aplica correcoes automaticamente.

O cache e o historico de investigacoes podem ser armazenados localmente.

Declaracoes historicas nao comprovam permissoes efetivas.

Uma migration sem alertas nao possui garantia de execucao segura.

## Roadmap

- [x] Analise PostgreSQL AST
- [x] Grafo de dependencias
- [x] Otimizacao de contexto
- [x] Classificacao de erros
- [x] Cache incremental
- [x] Migration Preflight
- [x] CLI
- [x] Protocolo MCP
- [x] Integracao Claude Code
- [ ] Validacao com Codex
- [ ] Benchmarks reproduziveis
- [ ] Auditoria de seguranca
- [ ] Distribuicao Python
- [ ] Lancamento publico

## Status

Projeto em desenvolvimento ativo.

Licenca definitiva e distribuicao publica pendentes.

---

<div align="center">

**Menos investigacao repetitiva. Mais entendimento.**

Migrivex

</div>
