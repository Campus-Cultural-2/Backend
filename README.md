# Campus Cultural Backend

API backend do projeto usando Python.

## Fluxo de desenvolvimento

O projeto usa **uma única branch de longa duração: `main`**. Não existe branch
`develop`. Para contribuir:

1. Clone o repositório e atualize a `main` (`git checkout main && git pull`).
2. Crie uma branch curta a partir da `main`, no formato `tipo/descricao-curta`.
3. Faça o desenvolvimento, rode os testes e valide o lint localmente
   (`uv run task format && uv run task check`).
4. Envie sua branch para o repositório remoto.
5. Abra uma Pull Request com destino para a branch `main`.
6. Após o CI verde e a aprovação na revisão, faça o merge da Pull Request.

A `main` é protegida por *branch protection*: só aceita commit via Pull Request com
a checagem `quality` do CI passando. O merge na `main` dispara o deploy automático.

O fluxo completo, com convenções de nome e o que fazer quando o CI falha, está em
[`CONTRIBUTING.md`](CONTRIBUTING.md).

## O que este projeto usa

- `FastAPI`: camada HTTP. Recebe requisições, valida entrada e devolve respostas da API.
- `Pydantic`: validação dos dados de entrada e saída da API.
- `SQLAlchemy`: camada de acesso a dados. Faz a comunicação com o banco SQLite.
- `Alembic`: controle de versões do banco de dados (migrations).
- `Pytest`: testes automatizados.
- `Ruff`: lint e formatação de código.
- `Taskipy`: atalhos para comandos frequentes.
- `SQLite`: banco de dados local em arquivo.

## Arquitetura usada

O projeto segue uma separação simples por camadas:

- `Controller`: recebe a requisição HTTP pelo FastAPI, valida os dados com Pydantic e chama a próxima camada.
- `Service`: concentra a regra de negócio.
- `Repository`: faz o acesso ao banco com SQLAlchemy.

Fluxo geral:

`Request HTTP -> Controller -> Service -> Repository -> Banco de Dados`

## Estrutura de pastas

- `api/features/`: código onde ficarão os recursos.
- `api/shared`: código reutilizável da aplicação.
- `database/config`: configuração do banco e da sessão.
- `tests`: testes automatizados.
- `alembic`: arquivos de migration.

## Como instalar as dependências

Se ainda não instalou as dependências do projeto:

```bash
uv sync
```

## Como iniciar o projeto

Comando para subir a API em modo de desenvolvimento:

```bash
uv run task dev
```

Este comando roda `alembic upgrade head` antes do servidor, então o banco local
(SQLite) é criado e atualizado sozinho. A aplicação **não** cria tabelas ao subir:
tanto aqui quanto em produção, quem define o formato do banco é o Alembic.

Depois disso, a API ficará disponível em:

- `http://127.0.0.1:8000`
- Documentação automática: `http://127.0.0.1:8000/docs`

## Eventos: horário final e presença

Todo evento tem `event_datetime` (início) e `event_end_datetime` (encerramento,
obrigatório e sempre depois do início). O campo `attendance_mode` define como a
presença dos inscritos é confirmada:

| `attendance_mode` | Como funciona |
|-------------------|---------------|
| `none` (padrão) | Sem confirmação: todos os inscritos contam como presentes (`attended: true`). |
| `professor` | O professor responsável ou um admin confirma na lista (checkbox) ou lendo o QR code do aluno. O aluno vê o código em `attendance_code`. |
| `student` | O aluno lê (ou digita) o código do evento, só entre o início e o fim do evento. |

Endpoints (todos exigem login; gerenciar presença é do professor dono do evento ou admin):

| Método e rota | Quem | O que faz |
|---------------|------|-----------|
| `GET /events/{id}/subscription` | aluno inscrito | Mostra a própria inscrição, com `checked_in_at` e `attendance_code` (modo `professor`). |
| `GET /events/{id}/participants` | dono ou admin | Lista os inscritos com `attended` e `checked_in_at`. |
| `PUT /events/{id}/participants/{user_id}/attendance` | dono ou admin | Marca ou desmarca a presença (`{"present": true}`). Só no modo `professor`, depois do início. |
| `POST /events/{id}/attendance/scan` | dono ou admin | Confirma a presença lendo o código do aluno (`{"code": "..."}`). Só no modo `professor`, depois do início. |
| `GET /events/{id}/attendance/code` | dono ou admin | Devolve o código do evento. Só no modo `student`. |
| `POST /events/{id}/attendance/check-in` | aluno inscrito | Confirma a própria presença com o código do evento. Só no modo `student`, durante o evento. |

Os códigos não ficam no banco: são calculados a partir do `JWT_SECRET_KEY`. Trocar
esse segredo invalida os códigos já distribuídos. Erros específicos:
`invalid_event_period`, `attendance_mode_mismatch`, `invalid_attendance_code` e
`attendance_window_closed` (com `details.reason` = `not_started` ou `ended`).

## Certificados dos alunos

Depois que o evento termina, o professor responsável (ou um admin) lança os
certificados. Um aluno recebe o certificado quando: o evento tem certificado
(`has_certificate`, com carga horária e grupo), o evento já terminou, o aluno
estava inscrito e a presença dele está confirmada (em eventos com
`attendance_mode = none`, todo inscrito conta como presente).

A carga horária e o grupo são copiados do evento no momento do lançamento: se o
evento for editado depois, os certificados já emitidos não mudam. Cada aluno
tem no máximo um certificado por evento, e lançar de novo não duplica: só inclui
quem passou a ser elegível desde o último lançamento.

| Rota | Quem usa | O que faz |
| --- | --- | --- |
| `POST /events/{id}/certificates` | dono ou admin | Lança os certificados dos elegíveis. Devolve `issued`, `already_issued` e `not_eligible`. |
| `GET /events/{id}/certificates` | dono ou admin | Lista os certificados já emitidos do evento. |
| `GET /events/{id}/certificates/me` | aluno | Certificado do aluno no evento (404 enquanto não lançado). |
| `GET /certificates/me` | aluno | Todos os certificados do aluno. |
| `GET /certificates/{id}` | dono do certificado, dono do evento ou admin | Um certificado. |
| `GET /certificates/{id}/pdf` | dono do certificado, dono do evento ou admin | Baixa o certificado em PDF (A4 paisagem), gerado na hora com `fpdf2`. |
| `GET /certificates/validate/{code}` | público | Confere a autenticidade pelo `validation_code`, sem expor RA. |

O certificado traz os dados do evento (nome, data, local), do aluno (nome, RA),
a carga horária, o grupo, quem emitiu e o `validation_code`. O app mostra o
documento na tela do aluno, que também pode baixá-lo em PDF. O envio por e-mail
fica para uma próxima etapa.

Erros: `certificate_not_available` (409, `details.reason` = `no_certificate` ou
`not_ended`) e `certificate_not_found` (404).

## Deploy

O deploy roda no Render e a configuracao esta versionada em
[`render.yaml`](render.yaml). O banco de producao e um Postgres no Neon.

### Como o deploy e disparado

Quem publica e o Render, nao o GitHub Actions. O servico observa a branch `main` e
reconstroi a aplicacao quando as checagens de um novo commit passam — comportamento
declarado em [`render.yaml`](render.yaml) no campo `autoDeployTrigger: checksPass`.

Nao existe um `deploy.yml` neste repositorio. O raciocinio por tras dessa escolha,
para quem precisar revisita-la:

- **Nenhuma credencial de producao no GitHub.** Um workflow de deploy precisaria de
  uma chave de API do Render guardada nos *secrets* do repositorio. Hoje nenhum
  workflow daqui usa `secrets`: o CI apenas le codigo e roda teste. Como o CI executa
  codigo que chega por Pull Request, manter o pipeline sem credencial reduz bastante
  o que um Pull Request malicioso conseguiria alcancar. As chaves ficam no painel do
  Render, que e quem precisa delas.
- **Uma unica descricao do processo.** O `render.yaml` ja define build, start,
  migrations, health check e variaveis. Um segundo arquivo descrevendo o mesmo deploy
  tenderia a divergir do primeiro com o tempo.
- **Recursos que a plataforma ja entrega.** O Render so conclui o deploy quando
  `/health` responde, guarda as versoes anteriores para rollback em um clique, e so
  encaminha trafego para a versao nova depois que ela sobe.
- **A garantia de codigo testado vem antes do deploy.** A `main` e protegida e so
  aceita commit via Pull Request com a checagem `quality` verde; o `checksPass` ainda
  exige que as checagens do commit passem antes de publicar.

Um workflow de deploy passa a fazer sentido quando a hospedagem nao observa o
repositorio (VPS, Kubernetes, publicacao em loja de aplicativos), quando existem
passos entre o build e a publicacao (imagem Docker, registry, testes de fumaca),
quando ha mais de um ambiente com aprovacao manual entre eles, ou quando o deploy
precisa coordenar mais de um repositorio.

### Quando algo da errado

O [`docs/RUNBOOK.md`](docs/RUNBOOK.md) reune os procedimentos de operacao: API
fora do ar, deploy que nao sobe, rollback, perda de dados no banco, troca do
segredo dos tokens, criacao do primeiro admin e os limites dos planos gratuitos.

### Monitoramento

O [`.github/workflows/monitoring.yml`](.github/workflows/monitoring.yml) verifica a
rota `/health` a cada 30 minutos e tambem pode ser disparado a mao. Se a aplicacao
nao responder, a execucao falha e o GitHub notifica por e-mail.

### Como o deploy funciona

1. Merge na `main` dispara o build no Render.
2. `pip install uv && uv sync --frozen --no-dev` instala as dependencias
   exatas do `uv.lock`.
3. `uv run alembic upgrade head` aplica as migrations pendentes. Se falhar,
   a aplicacao nao sobe.
4. `uv run uvicorn main:app` sobe a API.
5. O Render confere a rota `/health` para dar o deploy como concluido.

A aplicacao **nao cria tabelas ao subir**. Quem cria e altera o formato do
banco e o Alembic, no passo 3. Isso evita ter duas fontes de verdade sobre
o schema.

### Variaveis de ambiente em producao

Os valores ficam no painel do Render, nunca no repositorio. O `render.yaml`
declara apenas quais variaveis existem.

| Variavel | Valor |
|----------|-------|
| `ENVIRONMENT` | `production` |
| `DATABASE_URL` | string do Neon, colada como o Neon entrega |
| `JWT_SECRET_KEY` | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `SEED_DEFAULT_ADMIN` | `false` |
| `CORS_ORIGINS` | origens do front, separadas por virgula. Nao pode ser `*` |
| `CLOUDINARY_CLOUD_NAME` | painel do Cloudinary, em Settings > API Keys |
| `CLOUDINARY_API_KEY` | painel do Cloudinary, em Settings > API Keys (a chave precisa poder enviar e apagar imagens) |
| `CLOUDINARY_API_SECRET` | painel do Cloudinary, em Settings > API Keys |

Se alguma estiver errada, a aplicacao **se recusa a subir** e os logs do
Render listam exatamente o que esta faltando. Isso e proposital: e melhor
quebrar alto do que subir com um segredo publico ou com o SQLite.

### Primeiro admin em producao

Com `SEED_DEFAULT_ADMIN=false` nao existe nenhum admin no banco, e a API
bloqueia a criacao de admin de proposito. Para criar o primeiro, cadastre
um usuario normal pelo app e promova pelo SQL editor do Neon:

```sql
UPDATE users SET role = 'admin' WHERE email = 'seu-email@utfpr.edu.br';
```

### Plano free do Render

O servico dorme depois de ~15 min sem uso. A primeira requisicao depois
disso leva de 30 a 60 segundos. E esperado; nao e bug.


## Comandos úteis

Executar os testes:

```bash
uv run task test
```

Verificar problemas no código:

```bash
uv run task lint
```

Formatar o código:

```bash
uv run task format
```

Executar lint + testes:

```bash
uv run task check
```

Aplicar migrations:

```bash
uv run task db-upgrade
```

Criar uma nova migration:

```bash
uv run task db-revision -- "nome_da_migration"
```

## Banco de dados

O projeto usa SQLite. O banco local fica no arquivo:

`/backend/database/app.db`

Esse arquivo fica dentro da pasta do projeto e será criado localmente durante o uso da aplicação.

Se quiser limpar o banco local, use:

```bash
uv run task db-clean
```

Na próxima execução da aplicação, o arquivo será criado novamente.

## Testes

Rode a suíte inteira com:

```bash
uv run task test
```

Ela cobre usuários, eventos (limite de participantes, certificado, horário final),
inscrições, lista de inscritos e confirmação de presença.

## Observação

Este projeto foi organizado para ficar simples de entender e fácil de evoluir. A ideia é manter cada responsabilidade em sua própria camada, para o código ficar mais limpo e mais fácil de manter.
