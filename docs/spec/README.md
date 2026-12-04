# Spec 2.0 — pacotes de integração do veloxsearch-registry

**Status:** rascunho para revisão, 2026-11-12; normalização (§16) 2026-12-03 · **Schemas:** [`schemas/`](../../schemas/) ·
**Exemplo de conformidade:** [`examples/custom-logs/1.0.0/`](examples/custom-logs/1.0.0/) ·
**Guia para o VeloxMesh:** [`../mesh-integration-guide.md`](../mesh-integration-guide.md)

Esta spec define o formato que o registry publica e o VeloxMesh lê. Um pacote
2.0 descreve **o que pode ser configurado** numa integração: streams de coleta
do Fluent Bit (input, parsers, filters, processors), backend no OpenSearch
(template, ingest pipeline, ciclo de vida) e dashboards. O registry não compila
nada; o core do VeloxSearch verifica, valida, instala o backend e compila o YAML
do Fluent Bit que o VeloxAgent aplica.

"DEVE", "NÃO DEVE" e "PODE" têm o sentido da RFC 2119. Cada regra que um JSON
Schema não consegue expressar tem um número `Rn` (§14), implementado por
`scripts/validate_v2.py`.

---

## 1. Relação com o formato 1.x

| | 1.x (`integrations/`, `catalog.json`) | 2.0 (`packages/`) |
| --- | --- | --- |
| Consumidor | DaemonSet do cluster (receitas do core) | VeloxMesh / VeloxAgent |
| Configuração | template de texto + 8 tokens + `${var}` escalares | estrutura tipada, serializada pelo core |
| Formato Fluent Bit | clássico | YAML (≥ 3.2) |
| Versões | uma por id | várias, imutáveis |
| Nome dos artefatos | `veloxagent-<integração>-<sinal>-v<major>` (ADR-071) | `veloxagent-<stream>.<integração>-v<major>` |

As duas árvores coexistem. `integrations/` continua presa às receitas do core
pelos testes golden e não é editada à mão. Nada nesta spec muda o formato 1.x.

---

## 2. Layout

```
packages/
  index.json                         gerado (§10)
  <id>/<versão>/                     uma versão de um pacote; imutável depois de publicada
    manifest.yaml                    §4
    changelog.yaml                   schemas/changelog.schema.json
    docs/README.<en|es|pt>.md
    img/icon.svg
    streams/<stream>/
      stream.yaml                    §5
      index-template.json            §8.2
      ingest-pipeline.json           §8.3
      sample-event.json              documento como chega ao OpenSearch
      test/<caso>.log                entrada de teste do pipeline (F3)
      test/<caso>.expected.json      saída esperada do _simulate (F3)
    dashboards/<nome>.ndjson         §8.5
fluent-bit/<versão-fb>/
  inputs/<nome>.yaml                 catálogo de plugins (§9)
  filters/<nome>.yaml
  processors/<nome>.yaml
  parsers/<formato>.yaml
  multiline/<nome>.yaml
```

- **R1** `manifest.id` é igual ao diretório `<id>` e `manifest.version` ao diretório `<versão>`.
- **R2** Todo arquivo da versão, exceto `manifest.yaml`, está em `files:` com o sha256 correto, e nada além deles existe no diretório. Sem arquivos ocultos. `scripts/inventory.py` gera a lista.

---

## 3. Conceitos

- **Integração (pacote):** uma fonte com sentido para o operador (`nginx`, `system`, `custom-logs`).
- **Stream:** a unidade que o operador liga e desliga (≈ data stream do Elastic). Um input do Fluent Bit, seus campos, parsers, cadeia de processamento e backend.
- **Campo:** um parâmetro configurável, mostrado como controle de formulário e ligado (**bind**) a um destino: chave do plugin, template, pipeline ou ciclo de vida.
- **`signal`:** o que a stream é para o operador (`logs`, `metrics`, `traces`). Categoria, filtros e dashboards.
- **`event_type`:** o que o plugin emite de fato. **Decide o output**: `logs`/`traces` → `opensearch`; `metrics` → `opentelemetry` para o OTel Collector do deployment (guia §9).
- **Ativação:** o que uma política guarda para um pacote (§13).

---

## 4. Manifesto (`manifest.yaml`)

Schema: [`manifest.schema.json`](../../schemas/manifest.schema.json). Exemplo: [`examples/custom-logs/1.0.0/manifest.yaml`](examples/custom-logs/1.0.0/manifest.yaml).

| Campo | Obrigatório | Notas |
| --- | --- | --- |
| `spec_version` | sim | `"2.0"` |
| `id` | sim | `^[a-z0-9]([a-z0-9-]*[a-z0-9])?$`, até 48 |
| `version` | sim | semver; regras de mudança em §11 |
| `release` | sim | `ga`, `beta`, `experimental` |
| `title`, `summary` | sim | i18n |
| `description` | não | i18n |
| `categories` | sim | lista fechada (schema) |
| `icon`, `owner`, `license`, `docs`, `changelog` | não | caminhos relativos à versão |
| `compatibility` | sim | `min_mesh_version`, `min_agent_version`, `min_fluent_bit_version` (≥ 3.2.0), `os` |
| `streams` | sim | ids, na ordem de exibição; cada um em `streams/<id>/` |
| `dashboards` | não | ndjson de saved objects (§8.5) |
| `files` | sim | inventário (R2) |
| `signature` | sim | §12 |

O manifesto NÃO DEVE declarar output, endpoint, TLS do output, credencial do
coletor nem `[SERVICE]`: isso é do VeloxMesh (o schema recusa chaves desconhecidas).

- **R3** Cada id em `streams` tem `streams/<id>/stream.yaml` com o mesmo `id`; nenhum diretório de stream fica fora da lista.
- **R4** `compatibility.min_fluent_bit_version` ≥ `3.2.0`. `compatibility.os` contém o `os` de toda stream. `since` de uma stream, se existir, é ≥ o mínimo do pacote; o console esconde a stream e o compilador a ignora em agentes mais antigos.

---

## 5. Stream (`streams/<id>/stream.yaml`)

Schema: [`stream.schema.json`](../../schemas/stream.schema.json). Exemplo: [`examples/custom-logs/1.0.0/streams/log/stream.yaml`](examples/custom-logs/1.0.0/streams/log/stream.yaml).

```yaml
id: log                      # ^[a-z][a-z0-9_-]{0,31}$, sem ponto
title: {en, es, pt}
signal: logs
event_type: logs
enabled: true                # pré-selecionada
since: 5.0.0                 # opcional: Fluent Bit mínimo desta stream (plugin mais novo que o piso do pacote)
os: [linux, windows, darwin]
input:    {plugin, fixed, fields}
parsers:  [...]              # §5.3
multiline_parsers: [...]
parser_field: {default, title, group}
processors: {defaults: [...], allow: [...]}
backend:  {index_template, ingest_pipeline, custom_hooks, lifecycle, fields}
```

### 5.1 Input

- `plugin`: nome do plugin do Fluent Bit, presente no catálogo (§9).
- `fixed`: chaves que o pacote fixa e o operador não muda. Valores escalares ou listas; strings PODEM usar as referências de contexto (§7).
- `fields`: campos configuráveis (§6).

O compilador acrescenta `tag: {stream_tag}` e `parser:` (§5.3). O pacote NÃO DEVE declarar `tag`.

- **R5** `input.plugin` existe no catálogo de plugins para `compatibility.min_fluent_bit_version`, é `kind: input`, e o `os` da stream está contido no `os` do plugin.
- **R9** `event_type` da stream está em `event_types` do plugin. Plugins que emitem mais de um tipo (`opentelemetry`) exigem uma stream por tipo.

### 5.2 Processors

`processors.defaults` é a cadeia padrão, em ordem. Cada item tem `id`, `plugin`
(filter ou processor do catálogo), `title`, `enabled` (padrão `true`), `locked`
(não pode ser desligado), `fixed` e `fields`. `processors.allow` lista os plugins
que o operador pode acrescentar depois dos padrões.

O compilador anexa filters como processors do input sempre que o catálogo marca
`as_processor: true` (evita que o `Match` de uma integração pegue registros de
outra); caso contrário, gera filter global com `match: {stream_tag}`.

- **R12** Todo plugin em `defaults` e `allow` existe no catálogo, é `filter` ou `processor`, aceita o `event_type` da stream e não executa código (§9).
- **R13** Ids de processors são únicos na stream.

### 5.3 Parsers

`parsers` e `multiline_parsers` usam as chaves do manual do Fluent Bit. O
compilador emite cada um em `parsers:` / `multiline_parsers:` com nome
`<integração>.<stream>.<nome>`. `parser_field` gera o select de parser do input
com as opções `none` + `parsers`; o valor escolhido vira `parser:` do input.

- **R14** Nomes de parser são únicos na stream; `parser_field.default` é `none` ou um nome de `parsers`; `multiline_parsers` com `type: regex` têm regras que começam em `start_state`.

### 5.4 Backend

Obrigatório para `event_type` `logs`/`traces`; proibido (exceto omitido) para `metrics`, que não cria nada no OpenSearch. Detalhes em §8.

---

## 6. Campos e bindings

Schema: `common.schema.json#/$defs/field`.

### 6.1 Tipos

| `type` | Valor | Validação no core |
| --- | --- | --- |
| `string` | string de uma linha | `pattern` opcional |
| `text` | multilinha | só para binding que aceita multilinha |
| `integer` / `number` | i64 / f64 | `min`, `max` |
| `bool` | `true`/`false` | |
| `select` | um de `options` (ou `options_from`) | |
| `duration` | `^[0-9]+(ms\|s\|m\|h\|d)$` | |
| `size` | `^[0-9]+([kKmMgGtT][bB]?\|[bB])?$` | |
| `regex` | regex | compila |
| `password` | segredo | sem `default`; nunca na revisão |
| `yaml` | objeto | só `group: advanced`, `bind: {merge: true}` |

Atributos: `name` (único no escopo: input, cada processor, backend), `title`,
`description`, `placeholder`, `required`, `multi`, `default`, `group`, `since`,
`show_if`, `options`, `options_from`, `min`, `max`, `pattern`, `bind`.

Nenhum valor escalar PODE conter caractere de controle ou quebra de linha
(exceto `text`), porque vira chave de configuração.

### 6.2 Bindings

| Binding | Efeito no core |
| --- | --- |
| `{key: k}` | define a chave `k` do plugin |
| `{key: k, join: ","}` | lista → uma string unida |
| `{key: k, repeat: true}` | lista → lista YAML (chave multivalor) |
| `{key: k, omit_if: v}` | omite a chave quando o valor é `v` |
| `{key: k, prefix: "p "}` | prefixa cada valor |
| `{merge: true}` | (`yaml`) funde o objeto nas chaves do plugin |
| `{template: settings.a.b}` / `{template: mappings.a.b}` | define o caminho no component template `N@package` |
| `{pipeline_toggle: tag}` | `false` remove do pipeline o processor com esse `tag` |
| `{pipeline_param: tag.campo}` | define `campo` do processor com esse `tag` |
| `{lifecycle: delete_after}` | sobrepõe o padrão de `backend.lifecycle` |

- **R6** Binding `key` aponta para um parâmetro do plugin no catálogo, com tipo compatível; `operator_settable: false` só aceita `fixed`; parâmetro `secret` só aceita campo `password`; `multi: true` exige `join` ou `repeat` coerente com o `multi` do parâmetro; a chave não está também em `fixed`. `merge` só aceita chaves do catálogo fora de `fixed`.
- **R8** `default` tem o tipo do campo; default de `select` está nas opções; `show_if` aponta para um campo do mesmo escopo.
- **R15** `pipeline_toggle`/`pipeline_param` apontam para um `tag` existente em `ingest-pipeline.json`; `pipeline_toggle` só em campo `bool`. `template` só em stream com `index_template`. `lifecycle` só em stream com `backend.lifecycle`.

---

## 7. Referências de contexto (conjunto fechado)

Só em strings de `fixed`. Resolvidas pelo core na compilação.

| Referência | Valor |
| --- | --- |
| `{stream_tag}` | `velox.<integração>.<stream>` |
| `{artifact}` | `veloxagent-<stream>.<integração>-v<major>` |
| `{state_dir}` | diretório de estado do Fluent Bit no agente |
| `{integration}`, `{stream}`, `{package_version}` | identidade |

- **R7** Qualquer outra `{...}` em `fixed` é erro. `${...}` é proibido em pacotes (variáveis de ambiente são do core: credenciais e segredos).

---

## 8. Backend e nomes

### 8.1 Nome do artefato

> Streams normalizados (com `schema.family`, §16) usam os nomes de §16.3; esta
> seção vale só para streams ainda pendentes de migração.

`N = veloxagent-<stream>.<integração>-v<major>`, onde `<major>` é a major da
versão do pacote. O mesmo `N` nomeia data stream, component template
`N@package`, index template, ingest pipeline, política ISM e index pattern. O
prefixo `veloxagent-` é o que a conta do coletor pode escrever (ADR-070).

- **R22** `len(N) ≤ 200` e `N` é um nome de índice válido do OpenSearch.

### 8.2 `index-template.json`

Corpo de um component template do OpenSearch: `{"template": {"settings": {...}, "mappings": {...}}}`.
O core o instala como `N@package`, com os bindings `template` aplicados, e cria o
index template `N` com `composed_of: [N@package, N@custom]`, `index_patterns: [N]`,
`data_stream: {}` e `index.default_pipeline: N`. O pacote NÃO DEVE declarar
`index_patterns`, `data_stream`, `composed_of` nem `default_pipeline`.

### 8.3 `ingest-pipeline.json`

Corpo de um ingest pipeline. Processors que campos ligam, desligam ou ajustam
DEVEM ter `tag`. O core acrescenta, no fim, um processor `pipeline` que chama
`N@custom`.

### 8.4 Ciclo de vida e hooks

`backend.lifecycle` (`rollover_max_size`, `rollover_max_age`,
`rollover_max_docs`, `delete_after`) vira a política ISM `N`, com as
condições de rollover nos nomes do ISM do OpenSearch: `rollover_max_size` →
`min_size`, `rollover_max_age` → `min_index_age`, `rollover_max_docs` →
`min_doc_count` (o ISM recusa `min_max_size`). Com
`custom_hooks: true` (padrão) o core cria `N@custom` (component template e
pipeline vazios) se não existirem e nunca os sobrescreve: são do operador.

### 8.5 Dashboards (saved objects)

- O pacote NÃO DEVE incluir index patterns. O core cria um por stream `logs`/`traces`, com id e título `N`.
- Saved objects referenciam o index pattern de uma stream pelo id `stream:<stream>`.
- Ids de saved objects são locais ao pacote (`overview`, `events-over-time`). O core instala como `veloxagent-<integração>-v<major>-<id>` e reescreve todas as referências, incluindo `searchSourceJSON`.
- Dashboards de streams `metrics` consultam a datasource Prometheus do deployment e filtram pelos rótulos `velox_integration` e `velox_stream`.

- **R18** Toda referência `stream:<id>` aponta para uma stream `logs`/`traces` do pacote; ids locais são únicos no pacote; nenhuma referência aponta para fora do pacote.
- **R10** Stream `metrics` não tem `index_template`, `ingest_pipeline`, `lifecycle`, `custom_hooks` nem campos de backend (também no schema).
- **R11** Stream `logs`/`traces` tem `index_template` (também no schema); se o pipeline existir, o template não fixa `default_pipeline`.

---

## 9. Catálogo de plugins do Fluent Bit

Schema: [`plugin.schema.json`](../../schemas/plugin.schema.json). Um arquivo por
plugin em `fluent-bit/<versão-fb>/`, transcrito da página do plugin no manual
(`docs_url`), com `verified: true` depois de conferido parâmetro a parâmetro.

- `kind`: `input`, `filter`, `processor`, `parser_format`, `multiline_parser`.
- `event_types`: o que o input emite, ou o que o filter/processor aceita. É a fonte do `event_type` das streams.
- `as_processor`: se o filter roda anexado ao input.
- `requires`: capacidades do host (`root`, `systemd`, `docker_socket`, `kube_api`...).
- `params`: chave, tipo, `multi` (`no`/`join`/`repeat`), padrão, `since`, `secret`, `operator_settable`.

**Allowlist.** Nada que execute código no host entra no catálogo, e o core recusa
stream que o referencie:

| Excluído | Motivo |
| --- | --- |
| inputs `exec`, `exec_wasi` | executam comando / WASM |
| filters `lua`, `wasm` | executam script |
| processor `fluent_typed_scripting` | executa Lua |
| filter `tensorflow` | executa modelo; reavaliar |
| inputs `dummy`, `random`, `stdin` | só para teste |

- **R16** O catálogo não contém plugin excluído; cada `docs_url` é do manual oficial.

---

## 10. Catálogo de pacotes (`packages/index.json`)

Schema: [`index.schema.json`](../../schemas/index.schema.json). Gerado por
`scripts/build_index.py` a partir dos manifestos; nunca editado à mão. Para cada
versão: `release`, `path`, `manifest_sha256`, mínimos de compatibilidade, `os`,
`signals`, `event_types`. `latest` é a maior versão `ga` (ou a maior, se nenhuma
for `ga`).

O consumidor escolhe a maior versão cujos mínimos ele e os agentes da política
satisfazem, e confere `manifest_sha256` contra o manifesto baixado.

---

## 11. Versionamento e compatibilidade

Uma versão publicada é **imutável** (R19). Mudança = nova versão.

| Mudança | Versão mínima |
| --- | --- |
| Textos, dashboards, padrões de campo, novo campo opcional, nova stream, novo processor opcional | patch / minor |
| Campo novo `required` sem `default` | minor (o upgrade pede o valor) |
| Novo campo de mapping, novo processor de pipeline | minor |
| Remover ou mudar o tipo de um campo de mapping; mudar o `id` de uma stream | **major** (novo `N`) |
| Remover campo de formulário ou stream | minor, com entrada `breaking-change` no changelog |

- **R19** Versão já publicada em `main` não muda (CI compara com `main`); exceção: trocar a assinatura placeholder pela assinatura real, sem outra mudança no manifesto (o inventário `files:` prende os demais arquivos).
- **R20** Dentro de uma major, o mapping de cada stream é aditivo em relação à versão anterior: nenhum campo removido, nenhum tipo alterado.
- **R21** `version` é maior que todas as versões existentes do mesmo pacote.

Regras do upgrade do lado do Mesh: guia §10.

---

## 12. Assinatura 2.0

Mesmo algoritmo do 1.x ([signing.md do core](https://github.com/tornis-tecnologia/veloxsearch-oss/blob/main/docs/integrations/signing.md)), com a enumeração de arquivos vinda do inventário:

1. `manifest.yaml`: parse, remover `signature`, serializar com JCS (RFC 8785), `sha256`.
2. Para cada `files[].path`: `sha256` dos bytes brutos (o mesmo valor do inventário).
3. Lista `[[relpath, "sha256:<hex>"], ...]` com o manifesto como `manifest.yaml`, ordenada por `relpath` em bytes, serializada com JCS; `digest = SHA-256(lista)`.
4. `signature.value = base64(ed25519_sign(chave, digest))`, chave `velox-registry-2026-10`.

Verificação no core: manifesto válido, `key_id` conhecido, cada arquivo do
inventário presente e com o hash certo, digest recalculado, assinatura confere.
Qualquer falha recusa o pacote inteiro. `velox sign` / `velox verify` precisam
ganhar suporte a 2.0 (core).

---

## 13. Ativação

Schema: [`activation.schema.json`](../../schemas/activation.schema.json). Exemplo: [`examples/activations/custom-logs.json`](examples/activations/custom-logs.json).

O core guarda na revisão da política, por pacote: `package_id`,
`package_version`, `spec_version` e, por stream, `enabled`, valores do input,
`parser`, a cadeia de processors (padrões por `id`, acrescentados por `plugin`)
e valores de backend. Campo `password` guarda só `{"$secret": "<id>"}`. Stream
ausente = desligada; ativação vazia = streams com `enabled: true` e valores
padrão.

---

## 14. Regras de validação

Além dos schemas, `scripts/validate_v2.py` (F3) aplica:

| Regra | Resumo | Seção |
| --- | --- | --- |
| R1 | id/versão iguais aos diretórios | §2 |
| R2 | inventário completo e correto | §2 |
| R3 | streams listadas = diretórios, ids iguais | §4 |
| R4 | FB mínimo ≥ 3.2.0; `os` coerente | §4 |
| R5 | plugin do input no catálogo e no SO | §5.1 |
| R6 | bindings `key`/`merge` válidos contra o catálogo | §6.2 |
| R7 | só referências de contexto do conjunto fechado; sem `${...}` | §7 |
| R8 | defaults com o tipo certo; `show_if` válido | §6.1 |
| R9 | `event_type` emitido pelo plugin | §5.1 |
| R10 | stream `metrics` sem backend no OpenSearch | §8.5 |
| R11 | stream `logs`/`traces` com template | §8.5 |
| R12 | processors no catálogo, compatíveis, sem executar código | §5.2 |
| R13 | ids de processor únicos | §5.2 |
| R14 | parsers coerentes | §5.3 |
| R15 | bindings de backend apontam para tags/paths existentes | §6.2 |
| R16 | catálogo sem plugin excluído | §9 |
| R17 | todo texto de UI em `en`, `es` e `pt` | — |
| R18 | referências de saved objects internas e válidas | §8.5 |
| R19 | versão publicada imutável | §11 |
| R20 | mapping aditivo dentro da major | §11 |
| R21 | versão nova maior que as existentes | §11 |
| R22 | nome `N` válido e ≤ 200 | §8.1 |
| R23 | changelog tem a entrada da própria versão | — |
| R24 | todo `ingest-pipeline.json` passa nos casos de `test/` via `_simulate` | §2 |
| R25 | stream `logs`/`traces` declara `schema.family`; dataset e classes OCSF válidos | §16.2 |
| R26 | todo campo está no vocabulário (semconv 1.45.0 / OCSF 1.10.0) ou no namespace do pacote | §16.5 |
| R27 | envelope completo em todo documento de teste | §16.5 |
| R28 | nenhum nome ECS, deprecado ou fora do envelope | §16.5 |
| R29 | tipo do campo igual ao do vocabulário e nunca alterado no dataset | §16.5 |

---

## 15. Conformidade

| Ferramenta | Fase | O que garante |
| --- | --- | --- |
| `scripts/check_spec.py` | F1 | schemas válidos, exemplo conforme, variantes inválidas recusadas |
| `scripts/inventory.py` | F1 | gera e confere `files:` |
| `scripts/validate_v2.py` | F3 | R1–R29 |
| `scripts/vocab.py` | N0 | gera `vocab/` do semconv, do OCSF e do template do Data Prepper |
| `scripts/gen_base.py` | N0 | gera `base/` a partir de `vocab/`; `--check` no CI |
| `scripts/check_normalization.py` | N0 | R25–R29 recusam as variantes inválidas; `base/` atual |
| `scripts/install_backend.py` | N0 | instalação de referência do backend (base + pacote) |
| `scripts/build_index.py` | F3 | `packages/index.json` |
| `scripts/render.py` | F3 | compilador de referência: pacote + ativação → YAML do Fluent Bit; CI roda `fluent-bit --dry-run` |

---

## 16. Normalização (OpenTelemetry e OCSF)

Decisões 18–25 do `CLAUDE.md`. Nenhum campo ECS: cada stream que grava no
OpenSearch pertence a uma família, e o vocabulário vem das fontes oficiais,
gerado por script.

### 16.1 Famílias

| `schema.family` | Para | Forma do documento | Fonte do vocabulário |
| --- | --- | --- | --- |
| `otel` | observabilidade | modelo de log OpenTelemetry na forma do template "standard" do Data Prepper (`logs-otel-v1`) | semconv **1.45.0** |
| `ocsf` | segurança | evento OCSF nativo, sempre com `raw_data` | OCSF **1.10.0** |

Stream `metrics` não tem família (não grava no OpenSearch). O Fluent Bit
coleta só logs e métricas (decisão 27): stream `traces` é recusado; traces e
logs de aplicações instrumentadas com OpenTelemetry seguem o caminho do
OpenSearch (OTel Collector → Data Prepper, §16.8). Stream `logs` sem família
só é aceito enquanto listado em
`tests/normalization-pending.txt` (migração por fases; a lista some na N6).

### 16.2 Declaração

```yaml
schema:
  family: ocsf
  ocsf_classes: [3002, 4007]   # a primeira é a classe primária (§16.6)
```

- **R25** `family: otel|ocsf` exige `event_type: logs`; stream `traces` não existe.
  `ocsf_classes` só em `ocsf`, com classes existentes e não deprecadas no OCSF
  1.10.0. O dataset (`<pacote>.<stream>`, `-` → `_`) casa
  `^[a-z0-9_]+\.[a-z0-9_]+$` e não começa com `otel.` (`logs-otel-v1-*` é do
  Data Prepper).

### 16.3 Nomes

`<tipo>-<dataset>-<namespace>`, com `tipo` = `logs` (otel) ou `ocsf` e
`namespace` = `default` (fixo). Buscas transversais: `logs-*.*-*` (não pega o
`logs-otel-v1-*` do Data Prepper; some-o à busca para incluir logs OTLP) e
`ocsf-*-default` (não pega os `ocsf-<versão>-<classe>` da integração OCSF do
OpenSearch).

| Objeto | Nome (ex. `nginx/access`, versão 1.0.0) | Quem cria |
| --- | --- | --- |
| data stream | `logs-nginx.access-default` | OpenSearch, na 1ª escrita |
| index template | `logs-nginx.access` (casa `logs-nginx.access-*`) | core, a partir do pacote |
| component templates | `velox-otel-logs@base` (ou `velox-ocsf-<class_uid>@base` por classe) → `logs-nginx.access@package` → `logs-nginx.access@custom` | base: `base/`; pacote; operador |
| ingest pipeline do pacote | `logs-nginx.access-1.0.0` (versão no nome) | core, a partir do pacote |
| hook do operador | `logs-nginx.access@custom` (pipeline, chamado no fim do do pacote) | operador |
| pipeline final | `velox-otel-logs@final` / `velox-ocsf@final`, via `index.final_pipeline` | `base/` |
| ISM | `logs-nginx.access` | core |
| index pattern | `logs-nginx.access` (título `logs-nginx.access-*`) | core |
| saved objects | `velox-<pacote>-<id local>` | core |

O template do dataset é sempre o da maior versão instalada; o output do Fluent
Bit de cada agente indica o pipeline da versão da sua policy (`pipeline:`). Todas
as versões gravam no mesmo data stream, então um campo **nunca** muda de tipo
num dataset (R29), nem entre majors. Data stream OCSF usa `time` (epoch ms)
como campo de timestamp.

Convivência no cluster: Data Prepper (`logs-otel-v1-*`, `otel-v1-apm-span-*`,
`metrics-otel-v1-*`), integração OCSF do OpenSearch (`ocsf-1.1.0-<classe>*`) e
SS4O (`ss4o_*`) não colidem. O pattern `logs-*.*-*` pega todos os datasets
Velox e exclui os do Data Prepper (o dataset sempre tem um ponto).

### 16.4 Quem grava o quê

1. **Agente** (o compilador põe no Fluent Bit): `otel` →
   `resource.attributes.host.name` = `${VELOX_HOST_NAME}`,
   `resource.attributes.os.type` = `${VELOX_OS_TYPE}`; `ocsf` →
   `device.hostname` = `${VELOX_HOST_NAME}`. O VeloxAgent exporta as duas
   variáveis. O output grava em `<data stream>` com `write_operation: create` e
   `pipeline: <pipeline do pacote>`.
2. **Pipeline do pacote**: o compilador acrescenta no início a identidade
   (`instrumentationScope.{name,version}` = `velox.<pacote>`, versão; ou
   `metadata.product.{name,version,vendor_name}`) e no fim a chamada do hook
   `@custom`. O resto é do autor: levar o registro ao vocabulário.
3. **Pipeline final** (gerado, igual para todos): garante o envelope.
   - `otel`: `@timestamp`/`time`/`observedTime`, `severity.number` a partir do
     texto, chaves com ponto do agente nos seus lugares, e qualquer outra chave
     de raiz vira atributo (no OTel, campo de registro é atributo).
   - `ocsf`: `metadata.version`, `time` (de `@timestamp`), `category_uid`,
     `type_uid`, `class_name`, `category_name`, `severity`, padrões
     `activity_id`/`severity_id` = 0, chaves com ponto expandidas, e chave de
     raiz fora da classe vai para `unmapped`.

### 16.5 Regras do vocabulário

`vocab/` é gerado por `scripts/vocab.py` (semconv no tarball da tag, OCSF na
API do servidor de schema da versão, template do Data Prepper na tag 2.17.1) e
nunca é editado à mão; `base/` é gerado dele por `scripts/gen_base.py`.

- **R26** `otel`: toda chave em `attributes` e `resource.attributes` é um
  atributo do semconv 1.45.0 (ou fica abaixo de um atributo `template[...]`),
  ou está no namespace do pacote (`<pacote com _>.*`, ex. `custom_logs.*`).
  `ocsf`: todo caminho resolve na classe do documento (pelos objetos), ou fica
  em `unmapped.*`. Vale para o `@package` template e para os documentos
  esperados dos testes.
- **R27** Envelope em todo documento esperado (saída do pipeline do pacote +
  final). `otel`: `@timestamp`, `time`, `observedTime`, `body`,
  `instrumentationScope.name/version` (do pacote),
  `resource.attributes.host.name`; `severity.number` em 0..24. `ocsf`:
  `class_uid` entre as declaradas, `activity_id` do enum da classe,
  `type_uid = class_uid*100 + activity_id`, `category_uid`, `severity_id` e
  `status_id` dos enums, `metadata.version` = `1.10.0`,
  `metadata.product.name/version` do pacote, `raw_data`, e todo atributo
  obrigatório da classe (os de profile só quando o profile se aplica).
- **R28** Nenhum nome ECS (`message`, `event.*`, `log.level`, `client.ip`, ...),
  nenhum atributo deprecado no semconv (a mensagem diz o substituto) e, em
  `otel`, nenhuma chave de raiz fora do envelope; o `@package` template de
  `otel` só mapeia `attributes`, `resource` e `body`.
- **R29** Tipo do valor e do mapping igual ao do vocabulário (semconv
  `string`→keyword/text, `int`→long, ...; OCSF pelo tipo de dado: `ip_t`→ip,
  `timestamp_t`→date epoch_millis, ...), e o tipo de um campo nunca muda entre
  versões de um dataset normalizado.
- Stream normalizado tem pipeline e casos de teste (R24 vira erro); os
  documentos esperados são completos e comparados por igualdade.

### 16.6 Correlação

`base/correlation.json`: `host.name`, `user.name`, `client.address`,
`process.pid` e `trace_id` respondem pelo mesmo nome em `logs-*.*-*` e `ocsf-*-default` (o sufixo `-default` exclui os índices `ocsf-<versão>-<classe>` da integração OCSF do OpenSearch).
No `otel` são aliases da base para `resource.attributes.host.name`,
`attributes.user.name`, `attributes.client.address`,
`attributes.process.pid` e `traceId`. No `ocsf`, se o caminho existe em alguma
classe do stream o campo é nativo; senão o compilador cria um alias para o
candidato da classe primária (`device.hostname`, `actor.user.name`,
`src_endpoint.ip`, `actor.process.pid`). Limite conhecido: eventos de classe
secundária com o dado em outro caminho não entram na correlação.

### 16.7 Base

`base/component-templates/velox-otel-logs@base.json`: envelope do Data
Prepper 2.17.1 com duas correções (`observedTime` vinha com `"path"` em vez de
`"type"`; `severity.text.ignore_above` como string), `eventName` e
`schemaUrl` acrescentados, raiz `dynamic: false` e atributos dinâmicos.
`velox-ocsf-<class_uid>@base.json`: uma por classe não deprecada; objetos
tipados até dois níveis abaixo da raiz, mais fundo (ou em ciclo) vira
`flat_object` (pesquisável por caminho, sem explodir o mapping).
`base/index.json` traz as versões das fontes e o sha256 de cada arquivo.

### 16.8 Agente estrutura, pipeline normaliza (decisão 26)

O Fluent Bit entrega o registro estruturado; o ingest pipeline só o leva ao
padrão.

- **Inputs estruturados** (`systemd`, `kmsg`...) chegam com campos próprios;
  o pipeline renomeia e mapeia.
- **Arquivos de texto**: o pacote declara parsers `regex` em `parsers:`,
  baseados no parser nativo do Fluent Bit quando existe (`nginx`,
  `syslog-rfc3164`...) e estendidos onde ele perde dado. Eles rodam como
  processor `parser` em `processors.defaults`, com `locked: true`,
  `preserve_key: true` (a linha original vira `body` ou `raw_data`) e
  `reserve_data: true`. A referência ao parser usa as referências de contexto:
  `parser: "{integration}.{stream}.<nome>"`; uma lista tenta cada parser em
  ordem. Nomes de captura são curtos e neutros (`remote`, `code`); o nome do
  padrão só aparece no pipeline.
- **Tempo**: o parser converte (`time_key`, `time_format`, `time_keep:
  false`). Formato sem fuso (syslog tradicional, error.log do nginx) usa
  `time_system_timezone: true`: vale o fuso do agente (`TZ`, o do host que
  escreveu o arquivo). Formato sem ano usa o ano corrente do agente.
- **Pipeline**: renomeia para semconv / OCSF, enums (status HTTP → severidade,
  resultado → `activity_id` / `status_id`), `user_agent`, e o caso da linha que
  nenhum parser casou: OTel só com `body`, OCSF classe **0** (Base Event) com
  `message` e `raw_data`. Grok só nesse fallback, se preciso.
- Sem Lua nem scripts no agente (decisão 8): o que pede lógica fica no pipeline.

**Testes.** `scripts/fb_capture.py` roda o stream renderizado num Fluent Bit
real (Docker) sobre `test/<caso>.log` e grava o que o agente enviaria em
`test/<caso>.fb.json`; `pipeline_test.py` usa esse arquivo como entrada. O CI
recaptura em 3.2, 4.0, 4.2, 5.0 e latest e falha se alguma versão divergir:
o pacote funciona igual do mínimo (3.2) ao atual. Inputs que não rodam em
container (`systemd`, `kmsg`) usam `test/<caso>.in.json` capturado uma vez de
um host real, com valores sintéticos.

**Dashboards.** Campo usado numa visualização de stream normalizado tem de
estar mapeado (base + `@package` + aliases), ser agregável quando agregado,
aparecer na saída de algum caso de teste, e o histograma de datas usa o campo
de tempo do stream (`@timestamp` ou `time`).

**Papel do Fluent Bit (decisão 27).** Segue a arquitetura de ingestão de
observabilidade do OpenSearch: o Fluent Bit é coletor de **logs** (e de
métricas, por OTLP); entrega no OpenSearch direto (output `opensearch`, o data
stream com o pipeline do pacote) ou ao Data Prepper (output `http`, source
`http` em `/log/ingest`). Aplicações instrumentadas com OpenTelemetry (logs,
traces) vão por OTel Collector → Data Prepper → OpenSearch (`logs-otel-v1-*`,
`otel-v1-apm-span-*`), fora do Fluent Bit: o output `opensearch` descarta os
metadados OTLP e copiá-los exigiria script (decisão 8). Por isso não há pacote
`opentelemetry` nem família para traces. O envelope `otel` é o mesmo do Data
Prepper: logs de arquivo (Velox) e logs OTLP (Data Prepper) têm os mesmos
nomes de campo e se consultam juntos.
