# ViaMundo

Plataforma web colaborativa para descobrir pontos turísticos brasileiros, visualizar destinos no mapa, publicar locais para moderação e compartilhar avaliações.

## Objetivo

O ViaMundo conecta visitantes e viajantes a destinos turísticos reais. Visitantes exploram os locais aprovados; usuários cadastrados podem enviar pontos e avaliar destinos; administradores moderam os envios.

## Funcionalidades

- Cadastro, login e logout com senhas armazenadas por hash Werkzeug e sessões Flask.
- Perfis `usuario` e `administrador`, com painel e ações administrativas protegidas.
- Exploração de pontos aprovados em mapa Leaflet/OpenStreetMap, com busca por nome e filtros combinados de UF, cidade e categoria.
- Ordenação por avaliação média real, data ou nome.
- Cadastro de pontos com coordenadas, categoria, município IBGE e imagem JPEG/PNG/WEBP (limite de 2 MiB).
- Moderação com aprovação, rejeição justificada e exclusão administrativa.
- Avaliações de 1 a 5 estrelas, comentário opcional e limite de uma avaliação por usuário/ponto.
- API REST documentada em `/apidocs/`, incluindo CRUD de pontos e categorias.

## Tecnologias

Python, Flask, PostgreSQL hospedado no Supabase, Supabase Storage, Flask-WTF/CSRF, Werkzeug, Pillow, Flasgger, HTML, CSS, JavaScript, Leaflet, OpenStreetMap e API de localidades do IBGE.

## Estrutura

```text
app.py                  Aplicação Flask, rotas web e API
database.py             Conexão PostgreSQL via Psycopg
viamundo_postgres.sql   Schema inicial para Supabase PostgreSQL
templates/              Páginas Jinja/HTML
static/css/             Estilos
static/js/              Interações do frontend
static/images/          Imagens estáticas de interface
static/uploads/         Cópias locais temporárias de imagens (não versionar)
tests/                  Testes automatizados isolados
requirements.txt        Dependências da aplicação e dos testes
Procfile                Inicialização WSGI para Render
```

## Requisitos

- Python 3.11 ou superior.
- Projeto Supabase com PostgreSQL e o bucket público `viamundo-fotos`.
- Acesso à internet para IBGE, Leaflet/OpenStreetMap e geocodificação Nominatim opcional no cadastro.

## Instalação local (Windows / PowerShell)

No PowerShell, entre na pasta do projeto:

```powershell
Set-Location "C:\caminho\para\Projeto Alexandre"
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Se a política do PowerShell impedir a ativação do ambiente, use o executável diretamente:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## PostgreSQL e Supabase Storage

O banco PostgreSQL é hospedado no Supabase e acessado pelo backend com Psycopg. O arquivo `viamundo_postgres.sql` contém o schema inicial no schema `public`; ele não é executado automaticamente no deploy. Aplique-o apenas em um projeto Supabase ainda sem essas tabelas, após revisar o conteúdo. Ele usa `CREATE TABLE` sem `IF NOT EXISTS`, portanto não o execute novamente em um banco já provisionado.

Crie no Supabase Storage o bucket público `viamundo-fotos`. O backend envia as imagens ao Storage e mantém cópias em `static/uploads` como fallback temporário. Essa pasta é ignorada pelo Git e o disco do Render não deve ser considerado persistente; as imagens necessárias após reinicializações devem existir no Storage.

## Variáveis de ambiente

Copie o modelo somente se ainda não existir um `.env` (para preservar uma configuração local existente) e preencha-o localmente:

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
} else {
    Write-Output ".env já existe; configuração preservada."
}
```

Exemplo fictício, sem credenciais reais:

```dotenv
APP_ENV=development
SECRET_KEY=replace-with-a-long-random-secret

# No Render, prefira a connection string PostgreSQL do Supabase.
# Se DATABASE_URL estiver vazia, configure as variáveis PG_* abaixo.
DATABASE_URL=
PG_HOST=your-project.pooler.supabase.com
PG_PORT=5432
PG_USER=postgres.your-project-ref
PG_PASSWORD=replace-with-database-password
PG_NAME=postgres
PG_SSLMODE=require
# Opcional; necessário se PG_SSLMODE=verify-full.
PG_SSLROOTCERT=

# Use a URL-base do projeto, sem /rest/v1 ou /storage/v1.
SUPABASE_URL=https://your-project-ref.supabase.co
# Chave somente do backend; nunca a exponha no navegador.
SUPABASE_SECRET_KEY=replace-with-server-side-secret
```

Gere uma chave de sessão forte com `python -c "import secrets; print(secrets.token_hex(32))"`. Não versione `.env`. No Render, configure as variáveis no painel do serviço. `APP_ENV=production` e `SECRET_KEY` são necessários para iniciar com segurança; configure também `DATABASE_URL` ou o conjunto `PG_*`, além de `SUPABASE_URL` e `SUPABASE_SECRET_KEY` para habilitar uploads. A conexão PostgreSQL usa SSL (`require` por padrão). Se escolher `verify-full`, forneça o certificado raiz: `DB_SSLROOTCERT` (ou `DB_SSL_CA`) com `DATABASE_URL`, ou `PG_SSLROOTCERT` com as variáveis `PG_*`.

## Executar

Com `.venv` ativado e banco configurado:

```powershell
python app.py
```

- Aplicação local: <http://127.0.0.1:5000/>
- Swagger: <http://127.0.0.1:5000/apidocs/>

O servidor embutido é destinado somente ao desenvolvimento. Em produção, use o comando WSGI descrito em “Deploy”.

## Perfis e primeiro administrador

- `usuario`: pode enviar pontos e avaliar destinos aprovados.
- `administrador`: pode aprovar/rejeitar/excluir pontos e manter categorias pela API.
- Visitantes: podem consultar páginas públicas e avaliações.

O cadastro público sempre cria o perfil `usuario`; não existe campo de perfil no formulário/API de cadastro. Para criar o primeiro administrador, registre normalmente uma conta e, com acesso administrativo ao banco, promova somente o e-mail conferido:

```sql
UPDATE public.usuarios
SET perfil = 'administrador'
WHERE email = 'email-conferido@example.com'
  AND perfil = 'usuario';

SELECT id, nome, email, perfil
FROM public.usuarios
WHERE email = 'email-conferido@example.com';
```

Confira que a atualização afetou exatamente uma linha e faça login novamente. Não execute esse comando em endpoint público, não compartilhe credenciais do banco e não coloque senhas de administrador em arquivos do projeto.

## Rotas web principais

| Método | Caminho | Acesso |
|---|---|---|
| GET | `/` | Público |
| GET | `/explorar` | Público |
| GET/POST | `/cadastro`, `/login` | Público, CSRF em POST |
| POST | `/sair` | Sessão autenticada, CSRF |
| GET | `/perfil` | Sessão autenticada |
| GET/POST | `/cadastrar-ponto` | Usuário autenticado, CSRF em POST |
| GET | `/destino/<id>` | Público; somente ponto aprovado |
| POST | `/destino/<id>/avaliar` | Usuário autenticado, CSRF |
| GET | `/admin` | Administrador |
| POST | `/admin/aprovar/<id>`, `/admin/rejeitar/<id>`, `/admin/excluir/<id>` | Administrador, CSRF |

## API REST

As operações mutáveis exigem sessão Flask autenticada, perfil apropriado e token CSRF no cabeçalho `X-CSRFToken`. O token pode ser obtido pela página Flask autenticada, respeitando o cookie de sessão. A API usa respostas JSON para erros e não aceita o perfil do usuário no corpo.

| Método | Endpoint | Acesso / comportamento |
|---|---|---|
| GET | `/api/status` | Público; estado do serviço |
| GET | `/api/pontos` | Público; apenas aprovados; filtros `uf`, `cidade`, `categoria`, `nome`; ordenação `recentes`, `nome`, `avaliacao_desc`, `avaliacao_asc`; paginação opcional com `limite` (1–100) e `deslocamento` |
| GET | `/api/pontos/<id>` | Público; detalhe, média e avaliações; 404 se inexistente/não aprovado |
| POST | `/api/pontos` | Autenticado; cria ponto pendente, imagem em Base64 e MIME declarado |
| PUT/PATCH | `/api/pontos/<id>` | Proprietário ou administrador; atualiza campos, reenvia o ponto para moderação |
| DELETE | `/api/pontos/<id>` | Administrador; exclui ponto, avaliações e associações |
| GET | `/api/categorias`, `/api/categorias/<id>` | Público |
| POST | `/api/categorias` | Administrador; cria categoria |
| PUT/PATCH/DELETE | `/api/categorias/<id>` | Administrador; categoria em uso não pode ser excluída |

Exemplo de listagem:

```text
GET /api/pontos?uf=RJ&cidade=Rio%20de%20Janeiro&categoria=Cultura&ordenar=avaliacao_desc
```

O `POST /api/pontos` espera JSON com `nome`, `descricao`, `categoria`, `uf`, `cidade`, `latitude`, `longitude`, `imagem` (Base64) e `tipo_imagem` (`image/jpeg`, `image/png` ou `image/webp`). `codigo_ibge` é opcional. A imagem decodificada tem limite de 2 MiB e a requisição, de 4 MiB.

O Swagger em `/apidocs/` é a referência atual dos schemas, parâmetros, respostas, autenticação por sessão e CSRF.

## Testes

Os testes usam mocks/cliente de teste e não devem conectar nem alterar o banco ou o Storage:

```powershell
python -m pytest -q -p no:cacheprovider
```

Testes que dependam de PostgreSQL real, credenciais Supabase, serviços IBGE/Nominatim ou navegador devem ser executados separadamente; não use dados locais de produção/desenvolvimento como fixtures.

## Deploy no Render

O `Procfile` inicia o Gunicorn na porta fornecida pelo Render. Configure um Web Service conectado ao repositório:

1. Use `pip install -r requirements.txt` como comando de build.
2. Deixe o Render usar o `Procfile` (`gunicorn --bind 0.0.0.0:$PORT app:app`) ou configure esse mesmo comando como start command.
3. Configure no painel `APP_ENV=production`, `SECRET_KEY`, `SUPABASE_URL` e `SUPABASE_SECRET_KEY`.
4. Configure `DATABASE_URL` com a connection string PostgreSQL do Supabase. Como alternativa, forneça `PG_HOST`, `PG_USER`, `PG_NAME` e `PG_PASSWORD`; `PG_PORT` é opcional e assume `5432`. Use SSL; o código usa `require` por padrão.
5. Antes do primeiro uso, confirme que o schema PostgreSQL já foi provisionado no Supabase e que o bucket `viamundo-fotos` existe e é público. O deploy não executa scripts SQL nem cria o bucket.
6. Valide login, CSRF, acesso ao banco, uploads, exibição de fotos e Swagger no endereço HTTPS fornecido pelo Render. O cookie `Secure` é ativado com `APP_ENV=production`.

Não coloque segredos no repositório. O Render fornece `PORT`; não é necessário defini-la manualmente. Nenhum deploy é realizado por estas instruções.
