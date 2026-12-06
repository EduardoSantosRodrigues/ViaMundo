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

Python, Flask, MySQL, MySQL Connector/Python, Flask-WTF/CSRF, Werkzeug, Pillow, Flasgger, HTML, CSS, JavaScript, Leaflet, OpenStreetMap e API de localidades do IBGE.

## Estrutura

```text
app.py                  Aplicação Flask, rotas web e API
database.py             Conexão MySQL
viamundo.sql            Criação do banco e tabelas iniciais
migrations/              Migrações aditivas para bancos já existentes
templates/              Páginas Jinja/HTML
static/css/             Estilos
static/js/              Interações do frontend
static/images/          Imagens estáticas de interface
static/uploads/         Imagens submetidas pela comunidade (não versionar)
tests/                  Testes automatizados isolados
requirements.txt        Dependências da aplicação e dos testes
Procfile                Inicialização WSGI para Render
```

## Requisitos

- Python 3.11 ou superior.
- MySQL 8.0.16 ou superior (para aplicação efetiva das restrições `CHECK` do MySQL).
- MySQL Client para executar o script SQL pela linha de comando.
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

## Banco de dados MySQL

O script `viamundo.sql` cria o banco `viamundo`, as cinco tabelas principais, chaves estrangeiras, restrições de nota/coordenadas e índices de busca/avaliação, além das categorias iniciais. Execute uma única vez em um servidor vazio ou em que o banco ainda não exista; o script não apaga tabelas existentes.

No Prompt de Comando (`cmd.exe`):

```cmd
mysql -u root -p < viamundo.sql
```

No PowerShell:

```powershell
cmd /c "mysql -u root -p < viamundo.sql"
```

Informe a senha do MySQL somente no prompt do cliente. O script utiliza `CREATE TABLE IF NOT EXISTS`; se as tabelas já existirem, ele não as altera nem migra. Faça backup antes de qualquer ajuste manual em banco existente.

Para um banco `viamundo` que já existe, aplique a migração aditiva (cria somente índices ausentes; não apaga tabelas nem dados):

```cmd
mysql -u root -p viamundo < migrations\001_search_and_rating_indexes.sql
```

## Variáveis de ambiente

Copie o modelo somente se ainda não existir um `.env` (para preservar uma configuração local existente) e preencha-o localmente:

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
} else {
    Write-Output ".env já existe; configuração preservada."
}
```

Exemplo sem credenciais reais:

```dotenv
APP_ENV=development
SECRET_KEY=gere-um-valor-aleatorio-longo
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=seu_usuario
DB_PASSWORD=sua_senha
DB_NAME=viamundo
DB_SSL_CA=
```

Gere uma chave de sessão com `python -c "import secrets; print(secrets.token_hex(32))"` e coloque o resultado no `.env`, sem publicá-lo. `APP_ENV=production` exige `SECRET_KEY` e `DB_SSL_CA`; em produção o cookie é configurado como `Secure`, `HttpOnly` e `SameSite=Lax`. Em desenvolvimento, `Secure` fica desativado para permitir HTTP local. Nunca versione `.env`.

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
UPDATE viamundo.usuarios
SET perfil = 'administrador'
WHERE email = 'email-conferido@example.com'
  AND perfil = 'usuario';

SELECT id, nome, email, perfil
FROM viamundo.usuarios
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

Os testes usam mocks/cliente de teste e não devem conectar nem alterar o banco de desenvolvimento:

```powershell
python -m pytest -q -p no:cacheprovider
```

Os testes que dependem de MySQL real, credenciais, certificados Aiven, serviços IBGE/Nominatim ou navegador devem ser executados separadamente e reportados como dependências externas; não use os dados locais de produção/desenvolvimento como fixtures.

## Deploy (Render + Aiven)

O repositório contém `Procfile` para iniciar `gunicorn` na porta fornecida por `PORT`. No Render:

1. Configure o serviço como aplicação Python e use `pip install -r requirements.txt` no build.
2. Use `gunicorn --bind 0.0.0.0:$PORT app:app` como start command (o `Procfile` já declara o mesmo).
3. Configure `APP_ENV=production`, `SECRET_KEY` forte e as variáveis `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD` e `DB_NAME` com valores do Aiven.
4. Baixe o certificado CA do Aiven, disponibilize-o como arquivo secreto no serviço e configure `DB_SSL_CA` com o caminho desse arquivo.
5. Execute `viamundo.sql` no banco Aiven antes de iniciar a aplicação; aplique a migração de índices acima se as tabelas já existirem. Restrinja acessos de rede do banco ao serviço/ambiente necessário.
6. Valide login, CSRF, uploads, Swagger e conexão TLS no endereço gerado pela plataforma. O HTTPS é terminado pela plataforma; o cookie `Secure` está ativado em produção.

Nenhum deploy foi realizado e nenhuma URL de produção é presumida. Configure credenciais e certificados somente no painel seguro do provedor, não no código.
