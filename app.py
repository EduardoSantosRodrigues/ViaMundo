
import base64
import binascii
import io
import math
import os
import uuid
import warnings

from flask import (
    Flask,
    jsonify,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from werkzeug.utils import secure_filename
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

from psycopg import Error
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.rows import dict_row
from dotenv import load_dotenv
from flasgger import Swagger
from PIL import Image, UnidentifiedImageError
from flask_wtf.csrf import CSRFError, CSRFProtect
from database import conectar


# CONFIGURAÇÕES DO FLASK

load_dotenv()

AMBIENTE = os.getenv("APP_ENV", "development").strip().lower()
secret_key = os.getenv("SECRET_KEY")
if AMBIENTE == "production" and not secret_key:
    raise RuntimeError(
        "A variável SECRET_KEY é obrigatória em produção."
    )

app = Flask(__name__)

app.secret_key = secret_key or os.urandom(32)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = AMBIENTE == "production"
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024


def inicializar_cliente_supabase():
    supabase_url = (os.getenv("SUPABASE_URL") or "").strip()
    supabase_secret_key = (os.getenv("SUPABASE_SECRET_KEY") or "").strip()
    ausentes = [
        nome
        for nome, valor in (
            ("SUPABASE_URL", supabase_url),
            ("SUPABASE_SECRET_KEY", supabase_secret_key),
        )
        if not valor
    ]

    if ausentes:
        app.extensions["supabase"] = None
        app.logger.warning(
            "Cliente Supabase desativado; configure: %s.",
            ", ".join(ausentes),
        )
        return

    from supabase import create_client

    app.extensions["supabase"] = create_client(
        supabase_url,
        supabase_secret_key,
    )


inicializar_cliente_supabase()


# CONFIGURAÇÕES DE UPLOAD

app.config["UPLOAD_FOLDER"] = os.path.join(
    app.root_path, "static", "uploads"
)

EXTENSOES_PERMITIDAS = {"jpg", "jpeg", "png", "webp"}
LIMITE_IMAGEM_BYTES = 2 * 1024 * 1024
FORMATOS_IMAGEM = {
    "JPEG": "jpg",
    "PNG": "png",
    "WEBP": "webp"
}
TIPOS_MIME_IMAGEM = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp"
}
BUCKET_FOTOS_SUPABASE = "viamundo-fotos"
CARACTERES_BUSCA_COM_ACENTO = "áàâãäåçéèêëíìîïñóòôõöúùûüýÿ"
CARACTERES_BUSCA_SEM_ACENTO = "aaaaaaceeeeiiiinooooouuuuyy"


class ImagemMuitoGrande(ValueError):
    pass


class ErroStorageSupabase(RuntimeError):
    pass


swagger = Swagger(app)


@app.before_request
def configurar_limite_api_pontos():

    if request.method == "POST" and request.path == "/api/pontos":
        request.max_content_length = 4 * 1024 * 1024


csrf = CSRFProtect(app)


@app.errorhandler(RequestEntityTooLarge)
def handle_request_too_large(error):

    if request.path.startswith("/api/"):
        return jsonify({
            "erro": "A requisição excede o limite de tamanho permitido."
        }), 413

    return error.get_response()


@app.errorhandler(CSRFError)
def handle_csrf_error(error):

    if request.path.startswith("/api/"):
        if "usuario_id" not in session:
            return jsonify({
                "erro": "Autenticação necessária."
            }), 401

        return jsonify({
            "erro": "Token CSRF inválido ou ausente."
        }), 400

    return error.get_response()


@app.errorhandler(404)
def handle_not_found(error):
    if request.path.startswith("/api/"):
        return jsonify({"erro": "Recurso não encontrado."}), 404
    return error


@app.errorhandler(405)
def handle_method_not_allowed(error):
    if request.path.startswith("/api/"):
        return jsonify({"erro": "Método não permitido para este recurso."}), 405
    return error


# VERIFICA SE O USUÁRIO É ADMINISTRADOR

def usuario_e_admin():

    return (
        "usuario_id" in session
        and session.get("usuario_perfil") == "administrador"
    )


def _fechar_cursor_conexao(cursor, conexao):
    try:
        if cursor is not None:
            cursor.close()
    finally:
        if conexao is not None and not conexao.closed:
            conexao.close()


# VERIFICA A EXTENSÃO DA IMAGEM

def extensao_permitida(nome_arquivo):

    return (
        isinstance(nome_arquivo, str)
        and "." in nome_arquivo
        and nome_arquivo.rsplit(".", 1)[1].lower() in EXTENSOES_PERMITIDAS
    )


def validar_conteudo_imagem(conteudo, tipo_declarado=None):
    """Valida o formato real e a decodificação antes de aceitar uma imagem."""
    if not conteudo:
        raise ValueError("A imagem não pode estar vazia.")

    if len(conteudo) > LIMITE_IMAGEM_BYTES:
        raise ImagemMuitoGrande("A imagem excede o limite de 2 MB.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(conteudo)) as imagem:
                formato = imagem.format
                imagem.verify()

            if formato not in FORMATOS_IMAGEM:
                raise ValueError("Formato de imagem não permitido.")

            if tipo_declarado and formato != tipo_declarado:
                raise ValueError(
                    "O conteúdo não corresponde ao tipo de imagem informado."
                )

            with Image.open(io.BytesIO(conteudo)) as imagem:
                imagem.load()
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        UnidentifiedImageError,
        ValueError
    ) as error:
        if isinstance(error, ValueError):
            raise
        raise ValueError(
            "A imagem é inválida ou não pode ser decodificada."
        ) from error

    return FORMATOS_IMAGEM[formato]


def _bucket_fotos_supabase():
    cliente = app.extensions.get("supabase")
    if cliente is None:
        raise ErroStorageSupabase(
            "O armazenamento de imagens não está configurado."
        )
    return cliente.storage.from_(BUCKET_FOTOS_SUPABASE)


def _adicionar_urls_foto(registro):
    nome_imagem = registro.get("foto")
    nome_seguro = os.path.basename(nome_imagem) if nome_imagem else ""
    url_local = (
        url_for("static", filename=f"uploads/{nome_seguro}")
        if nome_seguro
        else None
    )
    url_publica = None

    if nome_seguro and app.extensions.get("supabase") is not None:
        try:
            url_publica = _bucket_fotos_supabase().get_public_url(nome_seguro)
        except Exception:
            app.logger.exception(
                "Falha ao gerar a URL pública da imagem do destino."
            )

    registro["foto_url"] = url_publica
    registro["foto_fallback_url"] = url_local


def _remover_arquivo_local(caminho, mensagem_log):
    try:
        os.remove(caminho)
    except FileNotFoundError:
        pass
    except OSError:
        app.logger.exception(mensagem_log)


def _remover_imagem_remota(nome_imagem, mensagem_log):
    if not nome_imagem:
        return

    try:
        _bucket_fotos_supabase().remove([os.path.basename(nome_imagem)])
    except Exception:
        app.logger.exception(mensagem_log)


def _remover_imagem_remota_se_nao_referenciada(cursor, nome_imagem):
    if not nome_imagem:
        return

    try:
        cursor.execute(
            """
            SELECT 1
            FROM pontos_turisticos
            WHERE foto = %s
            LIMIT 1
            """,
            (nome_imagem,)
        )
        if cursor.fetchone() is not None:
            return
    except Error:
        app.logger.exception(
            "Destino excluído, mas não foi possível verificar referências à imagem."
        )
        return

    _remover_imagem_remota(
        nome_imagem,
        "Destino excluído, mas falhou a remoção da imagem no Supabase Storage."
    )


def gravar_imagem(conteudo, extensao):
    nome_arquivo = secure_filename(f"{uuid.uuid4().hex}.{extensao}")
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    caminho = os.path.join(app.config["UPLOAD_FOLDER"], nome_arquivo)

    arquivo_criado = False
    try:
        with open(caminho, "xb") as arquivo:
            arquivo_criado = True
            arquivo.write(conteudo)
    except OSError:
        if arquivo_criado:
            try:
                os.remove(caminho)
            except FileNotFoundError:
                pass
            except OSError:
                app.logger.exception("Falha ao remover o arquivo parcial da imagem.")
        raise

    try:
        _bucket_fotos_supabase().upload(
            nome_arquivo,
            conteudo,
            file_options={
                "content-type": TIPOS_MIME_IMAGEM[extensao],
                "upsert": "false",
            },
        )
    except ErroStorageSupabase:
        _remover_arquivo_local(
            caminho,
            "Falha ao remover a cópia local após erro de configuração do Storage."
        )
        raise
    except Exception as erro:
        app.logger.exception("Falha ao enviar a imagem ao Supabase Storage.")
        _remover_arquivo_local(
            caminho,
            "Falha ao remover a cópia local após erro de upload remoto."
        )
        raise ErroStorageSupabase(
            "Não foi possível enviar a imagem ao armazenamento."
        ) from erro

    return nome_arquivo, caminho


# VALIDA E SALVA A IMAGEM ENVIADA PELO FORMULÁRIO

def salvar_imagem(imagem):

    if not imagem or not extensao_permitida(imagem.filename or ""):
        raise ValueError("Formato de imagem não permitido.")

    conteudo = imagem.stream.read(LIMITE_IMAGEM_BYTES + 1)
    extensao = validar_conteudo_imagem(conteudo)
    extensao_enviada = imagem.filename.rsplit(".", 1)[1].lower()

    if extensao == "jpg" and extensao_enviada not in {"jpg", "jpeg"}:
        raise ValueError("A extensão não corresponde ao conteúdo da imagem.")
    if extensao != "jpg" and extensao_enviada != extensao:
        raise ValueError("A extensão não corresponde ao conteúdo da imagem.")

    return gravar_imagem(conteudo, extensao)


# PÁGINA INICIAL

@app.route("/")
def inicio():

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)

        cursor.execute("""
            SELECT
                p.id,
                p.nome,
                p.descricao,
                p.foto,
                p.uf,
                p.cidade,
                STRING_AGG(c.nome, ', ') AS categoria
            FROM pontos_turisticos p
            LEFT JOIN ponto_categoria pc
                ON p.id = pc.ponto_id
            LEFT JOIN categorias c
                ON pc.categoria_id = c.id
            WHERE p.status = 'Aprovado'
            GROUP BY p.id
            ORDER BY p.criado_em DESC
            LIMIT 3
        """)

        destinos = cursor.fetchall()

        for destino in destinos:
            _adicionar_urls_foto(destino)

        return render_template(
            "index.html",
            destinos=destinos
        )

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# STATUS DA API

@app.route("/api/status")
def status():
    """
    Informa se a API está disponível.
    ---
    tags:
      - Sistema
    produces:
      - application/json
    responses:
      200:
        description: Serviço disponível.
        examples:
          application/json:
            projeto: ViaMundo
            servidor: online
    """

    return jsonify({
        "projeto": "ViaMundo",
        "servidor": "online"
    })


@app.route("/api/pontos", methods=["GET"])
def api_pontos():
    """
    Lista pontos aprovados; filtros podem ser combinados.
    ---
    tags:
      - Pontos turísticos
    parameters:
      - in: query
        name: uf
        type: string
        required: false
        minLength: 2
        maxLength: 2
        pattern: "^[A-Za-z]{2}$"
        description: UF com duas letras; será normalizada para maiúsculas.
      - in: query
        name: cidade
        type: string
        required: false
        maxLength: 100
        description: Cidade não vazia; pode ser combinada com uf.
      - in: query
        name: nome
        type: string
        required: false
        maxLength: 150
      - in: query
        name: categoria
        type: string
        required: false
        maxLength: 80
      - in: query
        name: ordenar
        type: string
        enum: [recentes, nome, avaliacao_desc, avaliacao_asc]
        required: false
      - in: query
        name: limite
        type: integer
        minimum: 1
        maximum: 100
        required: false
      - in: query
        name: deslocamento
        type: integer
        minimum: 0
        required: false
    produces:
      - application/json
    responses:
      200:
        description: Lista de destinos aprovados; pode ser vazia.
        schema:
          type: array
          items:
            type: object
            properties:
              id:
                type: integer
              nome:
                type: string
              descricao:
                type: string
              foto:
                type: string
              foto_url:
                type: string
                nullable: true
              foto_fallback_url:
                type: string
                nullable: true
              estado:
                type: string
              cidade:
                type: string
              latitude:
                type: number
              longitude:
                type: number
              categoria:
                type: string
                description: Categorias separadas por vírgula; pode ser nulo.
              media_estrelas:
                type: number
                example: 4.5
              total_avaliacoes:
                type: integer
                example: 2
      400:
        description: Filtro de UF ou cidade inválido.
        schema:
          type: object
          properties:
            erro:
              type: string
      500:
        description: Falha ao consultar os destinos.
        schema:
          type: object
          properties:
            erro:
              type: string
    """

    uf = None
    if "uf" in request.args:
        uf = request.args.get("uf", "").strip()

        if len(uf) != 2 or not uf.isascii() or not uf.isalpha():
            return jsonify({
                "erro": "O parâmetro 'uf' deve conter exatamente duas letras."
            }), 400

        uf = uf.upper()

    cidade = None
    if "cidade" in request.args:
        cidade = request.args.get("cidade", "").strip()

        if not cidade:
            return jsonify({
                "erro": "O parâmetro 'cidade' não pode ser vazio."
            }), 400

        if len(cidade) > 100:
            return jsonify({
                "erro": "O parâmetro 'cidade' deve ter no máximo 100 caracteres."
            }), 400

    nome = request.args.get("nome", "").strip()
    categoria = request.args.get("categoria", "").strip()
    ordenar = request.args.get("ordenar", "recentes").strip()
    if len(nome) > 150 or len(categoria) > 80:
        return jsonify({"erro": "Um dos filtros excede o tamanho permitido."}), 400

    ordenacoes = {
        "recentes": "p.criado_em DESC, p.id DESC",
        "nome": "p.nome ASC, p.id ASC",
        "avaliacao_desc": "media_estrelas DESC, total_avaliacoes DESC, p.nome ASC",
        "avaliacao_asc": "media_estrelas ASC, total_avaliacoes ASC, p.nome ASC"
    }
    if ordenar not in ordenacoes:
        return jsonify({
            "erro": "O parâmetro 'ordenar' não corresponde a uma opção válida."
        }), 400

    limite = None
    deslocamento = 0
    if "limite" in request.args:
        try:
            limite = int(request.args["limite"])
            deslocamento = int(request.args.get("deslocamento", "0"))
        except ValueError:
            return jsonify({
                "erro": "Limite e deslocamento devem ser números inteiros."
            }), 400
        if not 1 <= limite <= 100 or deslocamento < 0:
            return jsonify({
                "erro": "Limite deve estar entre 1 e 100 e deslocamento não pode ser negativo."
            }), 400
    elif "deslocamento" in request.args:
        return jsonify({
            "erro": "O deslocamento só pode ser usado junto com limite."
        }), 400

    condicoes = ["p.status = %s"]
    parametros = ["Aprovado"]

    if uf:
        condicoes.append("p.uf = %s")
        parametros.append(uf)

    if cidade:
        condicoes.append("p.cidade = %s")
        parametros.append(cidade)
    if nome:
        condicoes.append(
            "translate(lower(p.nome), %s, %s) "
            "LIKE translate(lower(%s), %s, %s)"
        )
        parametros.extend([
            CARACTERES_BUSCA_COM_ACENTO,
            CARACTERES_BUSCA_SEM_ACENTO,
            f"%{nome}%",
            CARACTERES_BUSCA_COM_ACENTO,
            CARACTERES_BUSCA_SEM_ACENTO
        ])
    if categoria:
        condicoes.append(
            "EXISTS (SELECT 1 FROM ponto_categoria filtro_pc "
            "JOIN categorias filtro_c ON filtro_c.id = filtro_pc.categoria_id "
            "WHERE filtro_pc.ponto_id = p.id AND filtro_c.nome = %s)"
        )
        parametros.append(categoria)

    sql = """
        SELECT
            p.id,
            p.nome,
            p.descricao,
            p.foto,
            p.uf AS estado,
            p.cidade,
            p.latitude,
            p.longitude,
            STRING_AGG(DISTINCT c.nome, ', ') AS categoria,
            MAX(COALESCE(av.media_estrelas, 0)) AS media_estrelas,
            MAX(COALESCE(av.total_avaliacoes, 0)) AS total_avaliacoes,
            p.criado_em
        FROM pontos_turisticos p
        LEFT JOIN ponto_categoria pc
            ON p.id = pc.ponto_id
        LEFT JOIN categorias c
            ON pc.categoria_id = c.id
        LEFT JOIN (
            SELECT ponto_id, COUNT(*) AS total_avaliacoes,
                AVG(estrelas) AS media_estrelas
            FROM avaliacoes
            GROUP BY ponto_id
        ) av ON av.ponto_id = p.id
        WHERE {}
        GROUP BY p.id
        ORDER BY {}
    """.format(" AND ".join(condicoes), ordenacoes[ordenar])
    if limite is not None:
        sql += " LIMIT %s OFFSET %s"
        parametros.extend([limite, deslocamento])

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)
        cursor.execute(sql, tuple(parametros))

        pontos = cursor.fetchall()

        for ponto in pontos:
            ponto["latitude"] = float(ponto["latitude"])
            ponto["longitude"] = float(ponto["longitude"])
            ponto["media_estrelas"] = float(ponto["media_estrelas"])
            _adicionar_urls_foto(ponto)

        return jsonify(pontos), 200

    except Error:
        app.logger.exception("Falha ao consultar destinos na API.")
        return jsonify({
            "erro": "Não foi possível consultar os destinos."
        }), 500

    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/pontos", methods=["POST"])
def api_criar_ponto():
    """
    Cadastra um ponto turístico pendente com uma imagem em Base64.
    ---
    tags:
      - Pontos turísticos
    consumes:
      - application/json
    produces:
      - application/json
    description: >
      Requer uma sessão Flask autenticada (cookie de sessão com usuario_id).
      A proteção CSRF global permanece ativa: envie um token CSRF válido no
      cabeçalho X-CSRFToken. A sessão, e não o JSON, determina o usuário.
    parameters:
      - in: header
        name: X-CSRFToken
        type: string
        required: true
        description: Token CSRF válido da sessão Flask.
      - in: body
        name: body
        required: true
        description: Dados do destino e conteúdo da imagem codificado em Base64.
        schema:
          type: object
          required:
            - nome
            - descricao
            - categoria
            - uf
            - cidade
            - latitude
            - longitude
            - imagem
            - tipo_imagem
          properties:
            nome:
              type: string
              maxLength: 150
            descricao:
              type: string
            categoria:
              type: string
              maxLength: 80
            uf:
              type: string
              minLength: 2
              maxLength: 2
              pattern: "^[A-Za-z]{2}$"
            cidade:
              type: string
              maxLength: 100
            latitude:
              type: number
              minimum: -90
              maximum: 90
            longitude:
              type: number
              minimum: -180
              maximum: 180
            codigo_ibge:
              type: integer
              minimum: 1
              maximum: 9999999
              description: Código do município, opcional quando fornecido pelo IBGE.
            imagem:
              type: string
              format: byte
              description: Base64 da imagem, com tamanho decodificado máximo de 2 MiB.
            tipo_imagem:
              type: string
              enum:
                - image/jpeg
                - image/png
                - image/webp
          example:
            nome: Parque de Exemplo
            descricao: Trilha e paisagem natural.
            categoria: Natureza
            uf: SP
            cidade: Sao Paulo
            latitude: -23.55
            longitude: -46.63
            codigo_ibge: 3550308
            imagem: iVBORw0KGgo=
            tipo_imagem: image/png
    responses:
      201:
        description: Ponto cadastrado com status Pendente.
        schema:
          type: object
          properties:
            id:
              type: integer
            status:
              type: string
              example: Pendente
      400:
        description: JSON, campos, categoria, CSRF ou imagem inválidos.
        schema:
          type: object
          properties:
            erro:
              type: string
      401:
        description: Não há sessão autenticada.
        schema:
          type: object
          properties:
            erro:
              type: string
      413:
        description: Requisição acima de 4 MiB ou imagem decodificada acima de 2 MiB.
        schema:
          type: object
          properties:
            erro:
              type: string
      415:
        description: Content-Type ou tipo MIME de imagem não suportado.
        schema:
          type: object
          properties:
            erro:
              type: string
      503:
        description: Supabase Storage indisponível para receber a imagem.
        schema:
          type: object
          properties:
            erro:
              type: string
      500:
        description: Falha interna ao cadastrar o destino.
        schema:
          type: object
          properties:
            erro:
              type: string
    """

    if "usuario_id" not in session:
        return jsonify({
            "erro": "Autenticação necessária."
        }), 401

    if not request.is_json:
        return jsonify({
            "erro": "O corpo da requisição deve ser JSON."
        }), 415

    try:
        dados = request.get_json()
    except RequestEntityTooLarge:
        return jsonify({
            "erro": "A requisição excede o limite de 4 MB."
        }), 413
    except BadRequest:
        return jsonify({
            "erro": "O JSON enviado é inválido."
        }), 400

    if not isinstance(dados, dict):
        return jsonify({
            "erro": "O corpo JSON deve ser um objeto."
        }), 400

    campos_obrigatorios = (
        "nome",
        "descricao",
        "categoria",
        "uf",
        "cidade",
        "latitude",
        "longitude",
        "imagem",
        "tipo_imagem"
    )

    for campo in campos_obrigatorios:
        if campo not in dados:
            return jsonify({
                "erro": f"O campo '{campo}' é obrigatório."
            }), 400

    campos_texto = (
        "nome",
        "descricao",
        "categoria",
        "uf",
        "cidade",
        "imagem",
        "tipo_imagem"
    )
    if any(not isinstance(dados[campo], str) for campo in campos_texto):
        return jsonify({
            "erro": "Os campos de texto devem ser enviados como strings."
        }), 400

    nome = dados["nome"].strip()
    descricao = dados["descricao"].strip()
    categoria = dados["categoria"].strip()
    uf = dados["uf"].strip()
    cidade = dados["cidade"].strip()
    imagem_base64 = dados["imagem"].strip()
    tipo_imagem = dados["tipo_imagem"].strip().lower()

    if not nome or len(nome) > 150:
        return jsonify({
            "erro": "O nome é obrigatório e deve ter no máximo 150 caracteres."
        }), 400

    if not descricao or len(descricao) > 10000:
        return jsonify({
            "erro": "A descrição é obrigatória e deve ter até 10000 caracteres."
        }), 400

    if not categoria or len(categoria) > 80:
        return jsonify({
            "erro": "A categoria é obrigatória e deve ter no máximo 80 caracteres."
        }), 400

    if len(uf) != 2 or not uf.isascii() or not uf.isalpha():
        return jsonify({
            "erro": "A UF deve conter exatamente duas letras."
        }), 400
    uf = uf.upper()

    if not cidade or len(cidade) > 100:
        return jsonify({
            "erro": "A cidade é obrigatória e deve ter no máximo 100 caracteres."
        }), 400

    latitude = dados["latitude"]
    longitude = dados["longitude"]
    if (
        isinstance(latitude, bool)
        or not isinstance(latitude, (int, float))
        or isinstance(longitude, bool)
        or not isinstance(longitude, (int, float))
    ):
        return jsonify({
            "erro": "Latitude e longitude devem ser números."
        }), 400

    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (OverflowError, ValueError):
        return jsonify({
            "erro": "Latitude e longitude devem ser números válidos."
        }), 400

    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return jsonify({
            "erro": "As coordenadas informadas são inválidas."
        }), 400

    codigo_ibge = dados.get("codigo_ibge")
    if codigo_ibge is not None and (
        isinstance(codigo_ibge, bool)
        or not isinstance(codigo_ibge, int)
        or not 1 <= codigo_ibge <= 9999999
    ):
        return jsonify({
            "erro": "O código IBGE deve ser um inteiro positivo de até 7 dígitos."
        }), 400

    extensoes_por_mime = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp"
    }

    if tipo_imagem not in extensoes_por_mime:
        return jsonify({
            "erro": "O tipo da imagem deve ser JPEG, PNG ou WEBP."
        }), 415

    if not imagem_base64:
        return jsonify({
            "erro": "A imagem não pode estar vazia."
        }), 400

    try:
        conteudo_imagem = base64.b64decode(imagem_base64, validate=True)
    except (binascii.Error, ValueError):
        return jsonify({
            "erro": "O conteúdo da imagem não é Base64 válido."
        }), 400

    if not conteudo_imagem:
        return jsonify({
            "erro": "A imagem não pode estar vazia."
        }), 400

    formatos_por_mime = {
        "image/jpeg": "JPEG",
        "image/png": "PNG",
        "image/webp": "WEBP"
    }

    try:
        extensao = validar_conteudo_imagem(
            conteudo_imagem,
            formatos_por_mime[tipo_imagem]
        )
    except ValueError as erro:
        if len(conteudo_imagem) > app.config["MAX_CONTENT_LENGTH"]:
            return jsonify({"erro": str(erro)}), 413
        return jsonify({
            "erro": str(erro)
        }), 400

    conexao = None
    cursor = None
    caminho_imagem = None
    nome_imagem = None
    imagem_criada = False

    try:
        conexao = conectar()
        cursor = conexao.cursor()

        cursor.execute(
            """
            SELECT id
            FROM categorias
            WHERE nome = %s
            """,
            (categoria,)
        )

        resultado_categoria = cursor.fetchone()
        if not resultado_categoria:
            return jsonify({
                "erro": "A categoria informada não existe."
            }), 400

        categoria_id = resultado_categoria[0]
        nome_imagem, caminho_imagem = gravar_imagem(
            conteudo_imagem,
            extensao
        )
        imagem_criada = True

        cursor.execute(
            """
            INSERT INTO pontos_turisticos (
                usuario_id,
                nome,
                descricao,
                foto,
                uf,
                cidade,
                codigo_ibge,
                latitude,
                longitude,
                status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                session["usuario_id"],
                nome,
                descricao,
                nome_imagem,
                uf,
                cidade,
                codigo_ibge,
                latitude,
                longitude,
                "Pendente"
            )
        )

        ponto_id = cursor.fetchone()[0]

        cursor.execute(
            """
            INSERT INTO ponto_categoria (ponto_id, categoria_id)
            VALUES (%s, %s)
            """,
            (ponto_id, categoria_id)
        )

        conexao.commit()

        return jsonify({
            "id": ponto_id,
            "status": "Pendente"
        }), 201

    except ErroStorageSupabase as erro:
        if conexao:
            try:
                conexao.rollback()
            except Error:
                app.logger.exception("Falha ao reverter a transação do ponto.")
        return jsonify({"erro": str(erro)}), 503

    except (Error, OSError):
        app.logger.exception("Falha ao cadastrar um ponto pela API.")

        if conexao:
            try:
                conexao.rollback()
            except Error:
                app.logger.exception("Falha ao reverter a transação do ponto.")

        if imagem_criada and nome_imagem:
            _remover_imagem_remota(
                nome_imagem,
                "Falha ao compensar o upload remoto após erro no cadastro pela API."
            )
        if imagem_criada and caminho_imagem:
            _remover_arquivo_local(
                caminho_imagem,
                "Falha ao remover a imagem local após erro no cadastro pela API."
            )

        return jsonify({
            "erro": "Não foi possível cadastrar o destino."
        }), 500

    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/pontos/<int:id>", methods=["GET"])
def api_detalhes_ponto(id):
    """
    Retorna um destino aprovado, seu resumo e suas avaliações.
    ---
    tags:
      - Pontos turísticos
    parameters:
      - in: path
        name: id
        type: integer
        required: true
        description: ID do destino.
    produces:
      - application/json
    responses:
      200:
        description: Detalhes do destino e avaliações.
        schema:
          type: object
          properties:
            id:
              type: integer
            nome:
              type: string
            descricao:
              type: string
            foto:
              type: string
            foto_url:
              type: string
              nullable: true
            foto_fallback_url:
              type: string
              nullable: true
            estado:
              type: string
            cidade:
              type: string
            latitude:
              type: number
            longitude:
              type: number
            categoria:
              type: string
              description: Categorias separadas por vírgula; pode ser nulo.
            resumo_avaliacoes:
              type: object
              properties:
                total_avaliacoes:
                  type: integer
                media_estrelas:
                  type: number
            avaliacoes:
              type: array
              items:
                type: object
                properties:
                  estrelas:
                    type: integer
                  comentario:
                    type: string
                  criado_em:
                    type: string
                    format: date-time
                  nome_usuario:
                    type: string
      404:
        description: Destino inexistente ou não aprovado.
        schema:
          type: object
          properties:
            erro:
              type: string
      500:
        description: Falha ao consultar os detalhes do destino.
        schema:
          type: object
          properties:
            erro:
              type: string
    """

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)

        cursor.execute("""
            SELECT
                p.id,
                p.nome,
                p.descricao,
                p.foto,
                p.uf AS estado,
                p.cidade,
                p.latitude,
                p.longitude,
                STRING_AGG(c.nome, ', ') AS categoria
            FROM pontos_turisticos p
            LEFT JOIN ponto_categoria pc
                ON p.id = pc.ponto_id
            LEFT JOIN categorias c
                ON pc.categoria_id = c.id
            WHERE p.id = %s
                AND p.status = %s
            GROUP BY p.id
        """, (id, "Aprovado"))

        destino = cursor.fetchone()

        if not destino:
            return jsonify({
                "erro": "Destino não encontrado."
            }), 404

        cursor.execute("""
            SELECT
                COUNT(*) AS total_avaliacoes,
                COALESCE(AVG(estrelas), 0) AS media_estrelas
            FROM avaliacoes
            WHERE ponto_id = %s
        """, (id,))

        resumo_avaliacoes = cursor.fetchone()
        resumo_avaliacoes["media_estrelas"] = float(
            resumo_avaliacoes["media_estrelas"]
        )

        cursor.execute("""
            SELECT
                avaliacoes.estrelas,
                avaliacoes.comentario,
                avaliacoes.criado_em,
                usuarios.nome AS nome_usuario
            FROM avaliacoes
            INNER JOIN usuarios
                ON avaliacoes.usuario_id = usuarios.id
            WHERE avaliacoes.ponto_id = %s
            ORDER BY avaliacoes.criado_em DESC
        """, (id,))

        avaliacoes = cursor.fetchall()

        for avaliacao in avaliacoes:
            if avaliacao["criado_em"] is not None:
                avaliacao["criado_em"] = avaliacao["criado_em"].isoformat()

        destino["latitude"] = float(destino["latitude"])
        destino["longitude"] = float(destino["longitude"])
        _adicionar_urls_foto(destino)
        destino["resumo_avaliacoes"] = resumo_avaliacoes
        destino["avaliacoes"] = avaliacoes

        return jsonify(destino), 200

    except Error:
        app.logger.exception("Falha ao consultar os detalhes do destino na API.")
        return jsonify({
            "erro": "Não foi possível consultar os detalhes do destino."
        }), 500

    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/pontos/<int:id>", methods=["PUT", "PATCH"])
def api_atualizar_ponto(id):
    """
    Atualiza campos de um ponto próprio ou de qualquer ponto como administrador.
    ---
    tags:
      - Pontos turísticos
    consumes:
      - application/json
    parameters:
      - in: path
        name: id
        type: integer
        required: true
      - in: header
        name: X-CSRFToken
        type: string
        required: true
        description: Token CSRF da sessão autenticada.
      - in: body
        name: body
        required: true
        schema:
          type: object
          properties:
            nome: {type: string, maxLength: 150}
            descricao: {type: string}
            categoria: {type: string, maxLength: 80}
            uf: {type: string, minLength: 2, maxLength: 2}
            cidade: {type: string, maxLength: 100}
            latitude: {type: number, minimum: -90, maximum: 90}
            longitude: {type: number, minimum: -180, maximum: 180}
            codigo_ibge: {type: integer, minimum: 1, maximum: 9999999}
          example:
            nome: Parque Atualizado
            descricao: Descricao atualizada.
            categoria: Natureza
            uf: SP
            cidade: Sao Paulo
            latitude: -23.55
            longitude: -46.63
            codigo_ibge: 3550308
        description: PUT exige todos os campos listados, exceto codigo_ibge; PATCH aceita os campos enviados.
    responses:
      200:
        description: Ponto atualizado e enviado novamente para moderação.
      400:
        description: Dados inválidos ou JSON malformado.
      401:
        description: Sessão ausente ou token CSRF inválido.
      403:
        description: O ponto pertence a outro usuário.
      404:
        description: Ponto inexistente.
      409:
        description: Categoria duplicada ou conflito de integridade.
      415:
        description: Content-Type não é application/json.
      500:
        description: Falha interna ao atualizar o ponto.
    """
    if "usuario_id" not in session:
        return jsonify({"erro": "Autenticação necessária."}), 401
    if not request.is_json:
        return jsonify({"erro": "O corpo da requisição deve ser JSON."}), 415

    try:
        dados = request.get_json()
    except BadRequest:
        return jsonify({"erro": "O JSON enviado é inválido."}), 400
    if not isinstance(dados, dict):
        return jsonify({"erro": "O corpo JSON deve ser um objeto."}), 400

    campos_permitidos = {
        "nome", "descricao", "categoria", "uf", "cidade",
        "latitude", "longitude", "codigo_ibge"
    }
    if set(dados) - campos_permitidos:
        return jsonify({"erro": "A requisição contém campos não permitidos."}), 400

    obrigatorios = {
        "nome", "descricao", "categoria", "uf", "cidade",
        "latitude", "longitude"
    }
    if request.method == "PUT" and not obrigatorios.issubset(dados):
        return jsonify({
            "erro": "PUT exige nome, descricao, categoria, uf, cidade, latitude e longitude."
        }), 400
    if not dados:
        return jsonify({"erro": "Informe ao menos um campo para atualizar."}), 400

    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)
        cursor.execute(
            """
            SELECT usuario_id, nome, descricao, uf, cidade, codigo_ibge,
                latitude, longitude
            FROM pontos_turisticos
            WHERE id = %s
            """,
            (id,)
        )
        ponto = cursor.fetchone()
        if not ponto:
            return jsonify({"erro": "Ponto não encontrado."}), 404
        if (
            int(ponto["usuario_id"]) != int(session["usuario_id"])
            and not usuario_e_admin()
        ):
            return jsonify({"erro": "Você não tem permissão para editar este ponto."}), 403

        cursor.execute(
            """
            SELECT c.nome, c.id
            FROM ponto_categoria pc
            JOIN categorias c ON c.id = pc.categoria_id
            WHERE pc.ponto_id = %s
            ORDER BY c.nome
            LIMIT 1
            """,
            (id,)
        )
        categoria_atual = cursor.fetchone()
        valores = {
            "nome": ponto["nome"],
            "descricao": ponto["descricao"],
            "uf": ponto["uf"],
            "cidade": ponto["cidade"],
            "latitude": float(ponto["latitude"]),
            "longitude": float(ponto["longitude"]),
            "categoria": categoria_atual["nome"] if categoria_atual else None
        }
        valores.update({chave: dados[chave] for chave in dados if chave in valores})

        for campo, limite in (("nome", 150), ("descricao", 10000), ("cidade", 100), ("categoria", 80)):
            valor = valores[campo]
            if not isinstance(valor, str):
                return jsonify({"erro": f"O campo '{campo}' deve ser texto."}), 400
            valores[campo] = valor.strip()
            if not valores[campo] or (limite and len(valores[campo]) > limite):
                return jsonify({"erro": f"O campo '{campo}' é obrigatório ou excede o limite."}), 400

        uf = valores["uf"]
        if not isinstance(uf, str) or len(uf.strip()) != 2 or not uf.strip().isascii() or not uf.strip().isalpha():
            return jsonify({"erro": "A UF deve conter exatamente duas letras."}), 400
        valores["uf"] = uf.strip().upper()

        for campo, minimo, maximo in (
            ("latitude", -90, 90),
            ("longitude", -180, 180)
        ):
            valor = valores[campo]
            if isinstance(valor, bool) or not isinstance(valor, (int, float)):
                return jsonify({"erro": f"O campo '{campo}' deve ser numérico."}), 400
            valores[campo] = float(valor)
            if not math.isfinite(valores[campo]) or not minimo <= valores[campo] <= maximo:
                return jsonify({"erro": "As coordenadas informadas são inválidas."}), 400

        codigo_ibge = ponto["codigo_ibge"]
        if "codigo_ibge" in dados:
            codigo_ibge = dados["codigo_ibge"]
            if codigo_ibge is not None and (
                isinstance(codigo_ibge, bool)
                or not isinstance(codigo_ibge, int)
                or not 1 <= codigo_ibge <= 9999999
            ):
                return jsonify({"erro": "O código IBGE deve ser um inteiro positivo de até 7 dígitos."}), 400

        cursor.execute(
            "SELECT id FROM categorias WHERE nome = %s",
            (valores["categoria"],)
        )
        categoria = cursor.fetchone()
        if not categoria:
            return jsonify({"erro": "A categoria informada não existe."}), 400

        cursor.execute(
            """
            UPDATE pontos_turisticos
            SET nome = %s, descricao = %s, uf = %s, cidade = %s,
                codigo_ibge = %s, latitude = %s, longitude = %s,
                status = 'Pendente', administrador_id = NULL,
                motivo_rejeicao = NULL, analisado_em = NULL
            WHERE id = %s
            """,
            (
                valores["nome"], valores["descricao"], valores["uf"],
                valores["cidade"], codigo_ibge, valores["latitude"],
                valores["longitude"], id
            )
        )
        if not categoria_atual or int(categoria_atual["id"]) != int(categoria["id"]):
            cursor.execute("DELETE FROM ponto_categoria WHERE ponto_id = %s", (id,))
            cursor.execute(
                "INSERT INTO ponto_categoria (ponto_id, categoria_id) VALUES (%s, %s)",
                (id, categoria["id"])
            )
        conexao.commit()
        return jsonify({"id": id, "status": "Pendente"}), 200
    except (UniqueViolation, ForeignKeyViolation):
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "A alteração conflita com os dados existentes."}), 409
    except Error:
        app.logger.exception("Falha ao atualizar o ponto pela API.")
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "Não foi possível atualizar o ponto."}), 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/pontos/<int:id>", methods=["DELETE"])
def api_excluir_ponto(id):
    """
    Exclui um ponto turístico; operação restrita a administradores.
    ---
    tags:
      - Pontos turísticos
    parameters:
      - in: path
        name: id
        type: integer
        required: true
      - in: header
        name: X-CSRFToken
        type: string
        required: true
        description: Token CSRF da sessão autenticada.
    responses:
      204:
        description: Ponto, avaliações e associações foram excluídos.
      401:
        description: Sessão ausente ou token CSRF inválido.
      403:
        description: Exclusão restrita a administradores.
      404:
        description: Ponto inexistente.
      500:
        description: Falha ao excluir o ponto.
    """
    if "usuario_id" not in session:
        return jsonify({"erro": "Autenticação necessária."}), 401
    if not usuario_e_admin():
        return jsonify({"erro": "Operação restrita a administradores."}), 403

    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor()
        cursor.execute("SELECT foto FROM pontos_turisticos WHERE id = %s", (id,))
        registro = cursor.fetchone()
        if not registro:
            return jsonify({"erro": "Ponto não encontrado."}), 404
        nome_imagem = registro[0]
        cursor.execute("DELETE FROM pontos_turisticos WHERE id = %s", (id,))
        conexao.commit()

        _remover_imagem_remota_se_nao_referenciada(cursor, nome_imagem)
        return "", 204
    except Error:
        app.logger.exception("Falha ao excluir o ponto pela API.")
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "Não foi possível excluir o ponto."}), 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/categorias", methods=["GET"])
def api_categorias():
    """
    Lista as categorias disponíveis para pontos turísticos.
    ---
    tags:
      - Categorias
    responses:
      200:
        description: Lista de categorias.
    """
    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)
        cursor.execute("SELECT id, nome FROM categorias ORDER BY nome")
        return jsonify(cursor.fetchall()), 200
    except Error:
        app.logger.exception("Falha ao consultar categorias.")
        return jsonify({"erro": "Não foi possível consultar as categorias."}), 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/categorias", methods=["POST"])
def api_criar_categoria():
    """
    Cria uma categoria; requer sessão de administrador e token CSRF.
    ---
    tags:
      - Categorias
    consumes:
      - application/json
    parameters:
      - in: header
        name: X-CSRFToken
        type: string
        required: true
      - in: body
        name: body
        required: true
        schema:
          type: object
          required: [nome]
          properties:
            nome: {type: string, maxLength: 80, example: Ecoturismo}
          example:
            nome: Ecoturismo
    responses:
      201: {description: Categoria criada.}
      400: {description: Nome inválido.}
      401: {description: Sessão ausente ou CSRF inválido.}
      403: {description: Acesso restrito a administradores.}
      409: {description: Categoria já existente.}
      415: {description: Content-Type não aceito.}
    """
    if "usuario_id" not in session:
        return jsonify({"erro": "Autenticação necessária."}), 401
    if not usuario_e_admin():
        return jsonify({"erro": "Operação restrita a administradores."}), 403
    if not request.is_json:
        return jsonify({"erro": "O corpo da requisição deve ser JSON."}), 415
    try:
        dados = request.get_json()
    except BadRequest:
        return jsonify({"erro": "O JSON enviado é inválido."}), 400
    nome = dados.get("nome") if isinstance(dados, dict) else None
    if not isinstance(nome, str) or not nome.strip() or len(nome.strip()) > 80:
        return jsonify({"erro": "Informe um nome com até 80 caracteres."}), 400

    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor()
        cursor.execute(
            "INSERT INTO categorias (nome) VALUES (%s) RETURNING id",
            (nome.strip(),)
        )
        categoria_id = cursor.fetchone()[0]
        conexao.commit()
        return jsonify({"id": categoria_id, "nome": nome.strip()}), 201
    except UniqueViolation:
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "Esta categoria já existe."}), 409
    except Error:
        app.logger.exception("Falha ao criar categoria.")
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "Não foi possível criar a categoria."}), 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/categorias/<int:id>", methods=["GET"])
def api_detalhes_categoria(id):
    """
    Consulta uma categoria pelo identificador.
    ---
    tags:
      - Categorias
    parameters:
      - in: path
        name: id
        type: integer
        required: true
    responses:
      200: {description: Categoria encontrada.}
      404: {description: Categoria inexistente.}
    """
    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)
        cursor.execute("SELECT id, nome FROM categorias WHERE id = %s", (id,))
        categoria = cursor.fetchone()
        if not categoria:
            return jsonify({"erro": "Categoria não encontrada."}), 404
        return jsonify(categoria), 200
    except Error:
        app.logger.exception("Falha ao consultar categoria.")
        return jsonify({"erro": "Não foi possível consultar a categoria."}), 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


@app.route("/api/categorias/<int:id>", methods=["PUT", "PATCH", "DELETE"])
def api_manter_categoria(id):
    """
    Atualiza ou exclui categoria; requer administrador e token CSRF válido.
    ---
    tags:
      - Categorias
    consumes:
      - application/json
    parameters:
      - in: path
        name: id
        type: integer
        required: true
      - in: header
        name: X-CSRFToken
        type: string
        required: true
      - in: body
        name: body
        required: false
        schema:
          type: object
          required: [nome]
          properties:
            nome: {type: string, maxLength: 80}
          example:
            nome: Cultura e Patrimonio
        description: Para PUT, envie o objeto completo. PATCH altera o nome informado. DELETE não exige corpo.
    responses:
      200: {description: Categoria atualizada.}
      204: {description: Categoria excluída e sem pontos associados.}
      400: {description: Dados inválidos.}
      401: {description: Sessão ausente ou CSRF inválido.}
      403: {description: Acesso restrito a administradores.}
      404: {description: Categoria inexistente.}
      409: {description: Categoria em uso ou nome duplicado.}
      415: {description: Content-Type não aceito.}
    """
    if "usuario_id" not in session:
        return jsonify({"erro": "Autenticação necessária."}), 401
    if not usuario_e_admin():
        return jsonify({"erro": "Operação restrita a administradores."}), 403

    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)
        cursor.execute("SELECT id, nome FROM categorias WHERE id = %s", (id,))
        categoria = cursor.fetchone()
        if not categoria:
            return jsonify({"erro": "Categoria não encontrada."}), 404

        if request.method == "DELETE":
            cursor.execute(
                "SELECT 1 FROM ponto_categoria WHERE categoria_id = %s LIMIT 1",
                (id,)
            )
            if cursor.fetchone():
                return jsonify({
                    "erro": "A categoria está associada a pontos turísticos."
                }), 409
            cursor.execute("DELETE FROM categorias WHERE id = %s", (id,))
            conexao.commit()
            return "", 204

        if not request.is_json:
            return jsonify({"erro": "O corpo da requisição deve ser JSON."}), 415
        try:
            dados = request.get_json()
        except BadRequest:
            return jsonify({"erro": "O JSON enviado é inválido."}), 400
        nome = dados.get("nome") if isinstance(dados, dict) else None
        if not isinstance(nome, str) or not nome.strip() or len(nome.strip()) > 80:
            return jsonify({"erro": "Informe um nome com até 80 caracteres."}), 400
        cursor.execute("UPDATE categorias SET nome = %s WHERE id = %s", (nome.strip(), id))
        conexao.commit()
        return jsonify({"id": id, "nome": nome.strip()}), 200
    except (UniqueViolation, ForeignKeyViolation):
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "Esta categoria já existe ou não pode ser removida."}), 409
    except Error:
        app.logger.exception("Falha ao manter categoria.")
        if conexao:
            conexao.rollback()
        return jsonify({"erro": "Não foi possível concluir a operação da categoria."}), 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


# EXPLORAR DESTINOS

# EXPLORAR DESTINOS
@app.route("/explorar")
def explorar():

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)

        cursor.execute("""
            SELECT
                p.id,
                p.nome,
                p.descricao,
                p.foto,
                p.uf AS estado,
                p.cidade,
                p.latitude,
                p.longitude,
                STRING_AGG(DISTINCT c.nome, ', ') AS categoria,
                MAX(COALESCE(av.media_estrelas, 0)) AS media_estrelas,
                MAX(COALESCE(av.total_avaliacoes, 0)) AS total_avaliacoes,
                p.criado_em
            FROM pontos_turisticos p
            LEFT JOIN ponto_categoria pc
                ON p.id = pc.ponto_id
            LEFT JOIN categorias c
                ON pc.categoria_id = c.id
            LEFT JOIN (
                SELECT ponto_id, COUNT(*) AS total_avaliacoes,
                    AVG(estrelas) AS media_estrelas
                FROM avaliacoes
                GROUP BY ponto_id
            ) av ON av.ponto_id = p.id
            WHERE p.status = 'Aprovado'
            GROUP BY p.id
            ORDER BY p.criado_em DESC
        """)

        pontos = cursor.fetchall()

        for ponto in pontos:
            ponto["latitude"] = float(ponto["latitude"])
            ponto["longitude"] = float(ponto["longitude"])
            ponto["media_estrelas"] = float(ponto["media_estrelas"])
            _adicionar_urls_foto(ponto)

        cursor.execute("SELECT id, nome FROM categorias ORDER BY nome")
        categorias = cursor.fetchall()

        return render_template(
            "explorar.html",
            pontos=pontos,
            categorias=categorias
        )

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# LOGIN

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        senha = request.form.get("senha", "")

        if not email or not senha:
            return "Preencha o e-mail e a senha!", 400

        conexao = None
        cursor = None

        try:
            conexao = conectar()
            cursor = conexao.cursor(row_factory=dict_row)

            cursor.execute(
                """
                SELECT id, nome, email, senha_hash, perfil
                FROM usuarios
                WHERE email = %s
                """,
                (email,)
            )

            usuario = cursor.fetchone()

            if usuario and check_password_hash(usuario["senha_hash"], senha):

                session.clear()

                session["usuario_id"] = usuario["id"]
                session["usuario_nome"] = usuario["nome"]
                session["usuario_perfil"] = usuario["perfil"]

                return redirect(url_for("inicio"))

            return "E-mail ou senha incorretos!", 401

        finally:
            _fechar_cursor_conexao(cursor, conexao)

    return render_template("login.html")


# CADASTRO DE USUÁRIOS

@app.route("/cadastro", methods=["GET", "POST"])
def cadastro():

    if request.method == "POST":

        nome = request.form.get("nome", "").strip()
        email = request.form.get("email", "").strip().lower()
        senha = request.form.get("senha", "")
        confirmar_senha = request.form.get("confirmar_senha", "")

        if not nome or not email or not senha or not confirmar_senha:
            return "Preencha todos os campos!", 400

        if len(nome) > 100 or len(email) > 150:
            return "Nome ou e-mail muito longo!", 400

        if len(senha) < 8:
            return "A senha precisa ter pelo menos 8 caracteres!", 400

        if senha != confirmar_senha:
            return "As senhas não coincidem!", 400

        senha_hash = generate_password_hash(senha)

        conexao = None
        cursor = None

        try:
            conexao = conectar()
            cursor = conexao.cursor()

            cursor.execute(
                """
                INSERT INTO usuarios (nome, email, senha_hash)
                VALUES (%s, %s, %s)
                """,
                (nome, email, senha_hash)
            )

            conexao.commit()

            return redirect(url_for("login"))

        except UniqueViolation:
            return "Este e-mail já está cadastrado!", 409

        finally:
            _fechar_cursor_conexao(cursor, conexao)

    return render_template("cadastro.html")


# SAIR DA CONTA

@app.route("/sair", methods=["POST"])
def sair():

    session.clear()

    return redirect(url_for("inicio"))


# PERFIL DO USUÁRIO

@app.route("/perfil")
def perfil():

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    return render_template("perfil.html")


# CADASTRAR PONTO TURÍSTICO

@app.route("/cadastrar-ponto", methods=["GET", "POST"])
def cadastrar_ponto():

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":

        nome = request.form.get("nome", "").strip()
        descricao = request.form.get("descricao", "").strip()
        categoria = request.form.get("categoria", "").strip()
        estado = request.form.get("estado", "").strip().upper()
        cidade = request.form.get("cidade", "").strip()
        codigo_ibge_form = request.form.get("codigo_ibge", "").strip()

        latitude = request.form.get("latitude", "").strip()
        longitude = request.form.get("longitude", "").strip()

        imagem = request.files.get("imagem")

        # VERIFICA OS CAMPOS OBRIGATÓRIOS

        if (
            not nome or not descricao or len(descricao) > 10000
            or not categoria or not estado or not cidade
        ):
            return "Preencha todos os campos!", 400

        if (
            len(nome) > 150
            or len(cidade) > 100
            or len(estado) != 2
            or not estado.isascii()
            or not estado.isalpha()
        ):
            return "Confira o tamanho do nome, cidade e estado!", 400

        if not imagem or imagem.filename == "":
            return "Envie uma foto do destino!", 400

        codigo_ibge = None
        if codigo_ibge_form:
            if not codigo_ibge_form.isdigit() or len(codigo_ibge_form) > 7:
                return "O código IBGE informado é inválido!", 400
            codigo_ibge = int(codigo_ibge_form)

        # VERIFICA AS COORDENADAS

        try:
            latitude = float(latitude)
            longitude = float(longitude)

        except (ValueError, TypeError):
            return "Informe uma localização válida!", 400

        if not math.isfinite(latitude) or not (-90 <= latitude <= 90):
            return "Latitude inválida!", 400

        if not math.isfinite(longitude) or not (-180 <= longitude <= 180):
            return "Longitude inválida!", 400

        try:
            nome_imagem, caminho_imagem = salvar_imagem(imagem)
        except ValueError as erro:
            return str(erro), 400
        except ErroStorageSupabase as erro:
            return str(erro), 503
        except OSError:
            app.logger.exception("Falha ao salvar a imagem do formulário.")
            return "Não foi possível salvar a imagem do destino.", 500

        conexao = None
        cursor = None

        try:
            conexao = conectar()
            cursor = conexao.cursor()

            # PROCURA A CATEGORIA

            cursor.execute(
                """
                SELECT id
                FROM categorias
                WHERE nome = %s
                """,
                (categoria,)
            )

            resultado_categoria = cursor.fetchone()

            if not resultado_categoria:
                _remover_imagem_remota(
                    nome_imagem,
                    "Falha ao compensar o upload remoto de categoria inexistente."
                )
                _remover_arquivo_local(
                    caminho_imagem,
                    "Falha ao remover a imagem local de categoria inexistente."
                )
                return "Categoria não encontrada!", 400

            categoria_id = resultado_categoria[0]

            # CADASTRA O PONTO TURÍSTICO

            cursor.execute(
                """
                INSERT INTO pontos_turisticos (
                    usuario_id,
                    nome,
                    descricao,
                    foto,
                    uf,
                    cidade,
                    codigo_ibge,
                    latitude,
                    longitude,
                    status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'Pendente')
                RETURNING id
                """,
                (
                    session["usuario_id"],
                    nome,
                    descricao,
                    nome_imagem,
                    estado,
                    cidade,
                    codigo_ibge,
                    latitude,
                    longitude
                )
            )

            ponto_id = cursor.fetchone()[0]

            # RELACIONA O PONTO COM A CATEGORIA

            cursor.execute(
                """
                INSERT INTO ponto_categoria (ponto_id, categoria_id)
                VALUES (%s, %s)
                """,
                (ponto_id, categoria_id)
            )

            conexao.commit()

            flash(
                "Seu ponto foi enviado para análise. Ele ficará público após a aprovação.",
                "success"
            )
            return redirect(url_for("explorar"))

        except (Error, OSError):

            if conexao:
                try:
                    conexao.rollback()
                except Error:
                    app.logger.exception("Falha ao reverter o cadastro do ponto.")

            _remover_imagem_remota(
                nome_imagem,
                "Falha ao compensar o upload remoto após erro no cadastro pelo formulário."
            )
            _remover_arquivo_local(
                caminho_imagem,
                "Falha ao remover a imagem local após erro no cadastro pelo formulário."
            )

            app.logger.exception("Falha ao cadastrar um ponto pelo formulário.")

            return "Não foi possível cadastrar o destino. Tente novamente.", 500

        finally:
            _fechar_cursor_conexao(cursor, conexao)

    conexao = None
    cursor = None
    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)
        cursor.execute("SELECT id, nome FROM categorias ORDER BY nome")
        categorias = cursor.fetchall()
        return render_template(
            "cadastrar_ponto.html",
            categorias=categorias
        )
    except Error:
        app.logger.exception("Falha ao carregar categorias do formulário.")
        return "Não foi possível carregar o formulário. Tente novamente.", 500
    finally:
        _fechar_cursor_conexao(cursor, conexao)


# PAINEL DO ADMINISTRADOR

@app.route("/admin")
def admin():

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    if not usuario_e_admin():
        return "Acesso negado! Somente administradores podem acessar esta página.", 403

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)

        cursor.execute("""
            SELECT
                pontos_turisticos.*,
                usuarios.nome AS nome_usuario
            FROM pontos_turisticos
            INNER JOIN usuarios
                ON pontos_turisticos.usuario_id = usuarios.id
            ORDER BY
                CASE
                    WHEN pontos_turisticos.status = 'Pendente' THEN 1
                    WHEN pontos_turisticos.status = 'Aprovado' THEN 2
                    ELSE 3
                END,
                pontos_turisticos.criado_em DESC
        """)

        pontos = cursor.fetchall()
        for ponto in pontos:
            _adicionar_urls_foto(ponto)

        cursor.execute("""
            SELECT
                avaliacoes.id,
                avaliacoes.estrelas,
                avaliacoes.comentario,
                avaliacoes.criado_em,
                usuarios.nome AS nome_usuario,
                pontos_turisticos.nome AS nome_ponto
            FROM avaliacoes
            INNER JOIN usuarios
                ON avaliacoes.usuario_id = usuarios.id
            INNER JOIN pontos_turisticos
                ON avaliacoes.ponto_id = pontos_turisticos.id
            ORDER BY avaliacoes.criado_em DESC
        """)

        avaliacoes = cursor.fetchall()

        return render_template(
            "admin.html",
            pontos=pontos,
            avaliacoes=avaliacoes
        )

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# EXCLUIR AVALIAÇÃO

@app.route("/admin/avaliacoes/<int:id>/excluir", methods=["POST"])
def excluir_avaliacao(id):

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    if not usuario_e_admin():
        return "Acesso negado!", 403

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor()

        cursor.execute(
            "SELECT id FROM avaliacoes WHERE id = %s",
            (id,)
        )

        if not cursor.fetchone():
            return "Avaliação não encontrada!", 404

        cursor.execute(
            "DELETE FROM avaliacoes WHERE id = %s",
            (id,)
        )

        conexao.commit()
        return redirect(url_for("admin"))

    except Error:
        if conexao:
            conexao.rollback()

        return "Não foi possível excluir a avaliação.", 500

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# APROVAR DESTINO

@app.route("/admin/aprovar/<int:id>", methods=["POST"])
def aprovar_destino(id):

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    if not usuario_e_admin():
        return "Acesso negado!", 403

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor()

        cursor.execute(
            """
            UPDATE pontos_turisticos
            SET status = 'Aprovado',
                motivo_rejeicao = NULL,
                administrador_id = %s,
                analisado_em = NOW()
            WHERE id = %s
            """,
            (session["usuario_id"], id)
        )

        conexao.commit()

        return redirect(url_for("admin"))

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# REJEITAR DESTINO

@app.route("/admin/rejeitar/<int:id>", methods=["POST"])
def rejeitar_destino(id):

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    if not usuario_e_admin():
        return "Acesso negado!", 403

    motivo = request.form.get("motivo_rejeicao", "").strip()
    if not motivo or len(motivo) > 2000:
        return "Informe um motivo de rejeição com até 2000 caracteres.", 400

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor()

        cursor.execute(
            """
            UPDATE pontos_turisticos
            SET status = 'Rejeitado',
                motivo_rejeicao = %s,
                administrador_id = %s,
                analisado_em = NOW()
            WHERE id = %s
            """,
            (motivo, session["usuario_id"], id)
        )

        conexao.commit()

        return redirect(url_for("admin"))

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# EXCLUIR DESTINO

@app.route("/admin/excluir/<int:id>", methods=["POST"])
def excluir_destino(id):

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    if not usuario_e_admin():
        return "Acesso negado!", 403

    conexao = None
    cursor = None
    nome_imagem = None

    try:
        conexao = conectar()
        cursor = conexao.cursor()

        # PROCURA A IMAGEM DO DESTINO

        cursor.execute(
            "SELECT foto FROM pontos_turisticos WHERE id = %s",
            (id,)
        )

        resultado = cursor.fetchone()

        if not resultado:
            return "Destino não encontrado!", 404

        nome_imagem = resultado[0]

        # EXCLUI O DESTINO DO BANCO

        cursor.execute(
            "DELETE FROM pontos_turisticos WHERE id = %s",
            (id,)
        )

        conexao.commit()
        _remover_imagem_remota_se_nao_referenciada(cursor, nome_imagem)

        return redirect(url_for("admin"))

    except Error:

        if conexao:
            conexao.rollback()

        return "Não foi possível excluir o destino.", 500

    finally:
        _fechar_cursor_conexao(cursor, conexao)



# DETALHES DO DESTINO

@app.route("/destino/<int:id>")
def detalhes(id):

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor(row_factory=dict_row)

        # BUSCA AS INFORMAÇÕES DO DESTINO

        cursor.execute("""
            SELECT
                p.id,
                p.nome,
                p.descricao,
                p.foto,
                p.uf AS estado,
                p.cidade,
                p.latitude,
                p.longitude,
                STRING_AGG(c.nome, ', ') AS categoria
            FROM pontos_turisticos p
            LEFT JOIN ponto_categoria pc
                ON p.id = pc.ponto_id
            LEFT JOIN categorias c
                ON pc.categoria_id = c.id
            WHERE p.id = %s
                AND p.status = 'Aprovado'
            GROUP BY p.id
        """, (id,))

        destino = cursor.fetchone()

        if not destino:
            return "Destino não encontrado!", 404

        _adicionar_urls_foto(destino)

        # BUSCA A MÉDIA DAS AVALIAÇÕES

        cursor.execute("""
            SELECT
                COUNT(*) AS total_avaliacoes,
                COALESCE(AVG(estrelas), 0) AS media_estrelas
            FROM avaliacoes
            WHERE ponto_id = %s
        """, (id,))

        resumo_avaliacoes = cursor.fetchone()
        resumo_avaliacoes["media_estrelas"] = float(
            resumo_avaliacoes["media_estrelas"]
        )

        # BUSCA OS COMENTÁRIOS

        cursor.execute("""
            SELECT
                avaliacoes.estrelas,
                avaliacoes.comentario,
                avaliacoes.criado_em,
                usuarios.nome AS nome_usuario
            FROM avaliacoes
            INNER JOIN usuarios
                ON avaliacoes.usuario_id = usuarios.id
            WHERE avaliacoes.ponto_id = %s
            ORDER BY avaliacoes.criado_em DESC
        """, (id,))

        avaliacoes = cursor.fetchall()

        # VERIFICA SE O USUÁRIO JÁ AVALIOU

        usuario_ja_avaliou = False

        if "usuario_id" in session:

            cursor.execute("""
                SELECT id
                FROM avaliacoes
                WHERE ponto_id = %s
                    AND usuario_id = %s
            """, (id, session["usuario_id"]))

            usuario_ja_avaliou = cursor.fetchone() is not None

        return render_template(
            "detalhes.html",
            destino=destino,
            destino_id=id,
            resumo_avaliacoes=resumo_avaliacoes,
            avaliacoes=avaliacoes,
            usuario_ja_avaliou=usuario_ja_avaliou
        )

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# CADASTRAR AVALIAÇÃO

@app.route("/destino/<int:id>/avaliar", methods=["POST"])
def avaliar_destino(id):

    if "usuario_id" not in session:
        return redirect(url_for("login"))

    estrelas = request.form.get("estrelas", "").strip()
    comentario = request.form.get("comentario", "").strip()

    # VERIFICA A NOTA

    try:
        estrelas = int(estrelas)
    except (ValueError, TypeError):
        return "Selecione uma nota válida!", 400

    if estrelas < 1 or estrelas > 5:
        return "A nota deve ser entre 1 e 5 estrelas!", 400

    if len(comentario) > 2000:
        return "O comentário deve ter no máximo 2000 caracteres!", 400

    conexao = None
    cursor = None

    try:
        conexao = conectar()
        cursor = conexao.cursor()

        # VERIFICA SE O DESTINO EXISTE E ESTÁ APROVADO

        cursor.execute("""
            SELECT id
            FROM pontos_turisticos
            WHERE id = %s AND status = 'Aprovado'
        """, (id,))

        if not cursor.fetchone():
            return "Destino não encontrado!", 404

        # CADASTRA A AVALIAÇÃO

        cursor.execute("""
            INSERT INTO avaliacoes (
                usuario_id,
                ponto_id,
                estrelas,
                comentario
            )
            VALUES (%s, %s, %s, %s)
        """, (
            session["usuario_id"],
            id,
            estrelas,
            comentario or None
        ))

        conexao.commit()

        return redirect(url_for("detalhes", id=id))

    except UniqueViolation:
        return "Você já avaliou este destino!", 409

    except Error:
        if conexao:
            conexao.rollback()

        return "Não foi possível registrar sua avaliação.", 500

    finally:
        _fechar_cursor_conexao(cursor, conexao)


# INICIAR SERVIDOR

if __name__ == "__main__":
    app.run(debug=AMBIENTE == "development")
