import os

from dotenv import load_dotenv

load_dotenv()


_SSL_MODES = {"require", "verify-ca", "verify-full"}
_VALID_SSL_MODES = _SSL_MODES | {"disable", "allow", "prefer"}


def conectar():
    ambiente = os.getenv("APP_ENV", "development").strip().lower()
    database_url = (os.getenv("DATABASE_URL") or "").strip()
    pg_host = (os.getenv("PG_HOST") or "").strip()
    pg_user = (os.getenv("PG_USER") or "").strip()
    pg_name = (os.getenv("PG_NAME") or "").strip()
    pg_password = os.getenv("PG_PASSWORD", "")
    usar_configuracao_pg = not database_url and bool(pg_host)

    if usar_configuracao_pg:
        ausentes = []
        if not pg_user:
            ausentes.append("PG_USER")
        if not pg_name:
            ausentes.append("PG_NAME")
        if ambiente == "production" and not pg_password:
            ausentes.append("PG_PASSWORD")
        if ausentes:
            raise RuntimeError(
                "Configure as variáveis de banco obrigatórias: "
                + ", ".join(ausentes)
            )

        try:
            porta = int(os.getenv("PG_PORT", "5432"))
        except ValueError as erro:
            raise RuntimeError("PG_PORT deve ser um número inteiro.") from erro

        if not 1 <= porta <= 65535:
            raise RuntimeError("PG_PORT deve estar entre 1 e 65535.")
    elif not database_url:
        obrigatorias = ("DB_HOST", "DB_USER", "DB_NAME")
        ausentes = [nome for nome in obrigatorias if not os.getenv(nome)]
        if ambiente == "production" and not os.getenv("DB_PASSWORD"):
            ausentes.append("DB_PASSWORD")
        if ausentes:
            raise RuntimeError(
                "Configure as variáveis de banco obrigatórias: "
                + ", ".join(ausentes)
            )

        try:
            porta = int(os.getenv("DB_PORT", "5432"))
        except ValueError as erro:
            raise RuntimeError("DB_PORT deve ser um número inteiro.") from erro

        if not 1 <= porta <= 65535:
            raise RuntimeError("DB_PORT deve estar entre 1 e 65535.")

    try:
        import psycopg
        from psycopg.conninfo import conninfo_to_dict, make_conninfo
    except ImportError as erro:
        raise RuntimeError(
            "Instale psycopg[binary] para conectar ao PostgreSQL."
        ) from erro

    try:
        url_options = conninfo_to_dict(database_url) if database_url else {}
    except psycopg.ProgrammingError:
        raise RuntimeError(
            "DATABASE_URL inválida ou malformada; verifique o formato."
        ) from None

    sslmode_url_informado = "sslmode" in url_options
    sslmode_url = (url_options.get("sslmode") or "").strip().lower()
    if sslmode_url_informado and sslmode_url not in _VALID_SSL_MODES:
        raise RuntimeError(
            "DATABASE_URL contém uma configuração sslmode inválida."
        )
    if (
        ambiente == "production"
        and sslmode_url_informado
        and sslmode_url not in _SSL_MODES
    ):
        raise RuntimeError(
            "Em produção, DATABASE_URL deve usar sslmode=require, "
            "verify-ca ou verify-full."
        )

    if usar_configuracao_pg:
        certificado_ca = (os.getenv("PG_SSLROOTCERT") or "").strip()
        sslmode_configurado = (os.getenv("PG_SSLMODE") or "").strip().lower()
        nome_sslmode = "PG_SSLMODE"
    else:
        certificado_env = (
            (os.getenv("DB_SSLROOTCERT") or "").strip()
            or (os.getenv("DB_SSL_CA") or "").strip()
        )
        certificado_ca = certificado_env or (
            (url_options.get("sslrootcert") or "").strip()
        )
        sslmode_configurado = (os.getenv("DB_SSLMODE") or "").strip().lower()
        nome_sslmode = "DB_SSLMODE"

    if certificado_ca and not os.path.isfile(certificado_ca):
        raise RuntimeError(
            "O arquivo de certificado raiz configurado não foi encontrado."
        )

    if sslmode_configurado and sslmode_configurado not in _VALID_SSL_MODES:
        raise RuntimeError(
            f"{nome_sslmode} contém uma configuração inválida."
        )
    if ambiente == "production" and sslmode_configurado in {
        "disable",
        "allow",
        "prefer",
    }:
        raise RuntimeError(
            f"Em produção, {nome_sslmode} deve usar require, verify-ca ou "
            "verify-full."
        )

    if sslmode_configurado:
        sslmode = sslmode_configurado
    elif sslmode_url_informado:
        sslmode = sslmode_url
    else:
        sslmode = "verify-full" if certificado_ca else "require"

    if sslmode == "verify-full" and not certificado_ca:
        if usar_configuracao_pg:
            certificado_configuracao = "PG_SSLROOTCERT"
        elif database_url:
            certificado_configuracao = (
                "DB_SSLROOTCERT (ou DB_SSL_CA) ou sslrootcert na DATABASE_URL"
            )
        else:
            certificado_configuracao = "DB_SSLROOTCERT (ou DB_SSL_CA)"
        raise RuntimeError(
            "sslmode=verify-full exige um certificado raiz. "
            f"Configure {certificado_configuracao} com o caminho do arquivo."
        )

    parametros_conexao = {
        "sslmode": sslmode,
        "connect_timeout": 10,
    }
    if certificado_ca:
        parametros_conexao["sslrootcert"] = certificado_ca

    try:
        if database_url:
            conninfo = make_conninfo(database_url, **parametros_conexao)
        else:
            if usar_configuracao_pg:
                configuracao = {
                    "host": pg_host,
                    "port": porta,
                    "user": pg_user,
                    "password": pg_password,
                    "dbname": pg_name,
                    **parametros_conexao,
                }
            else:
                configuracao = {
                    "host": os.getenv("DB_HOST"),
                    "port": porta,
                    "user": os.getenv("DB_USER"),
                    "password": os.getenv("DB_PASSWORD", ""),
                    "dbname": os.getenv("DB_NAME"),
                    **parametros_conexao,
                }
            conninfo = make_conninfo(**configuracao)
    except psycopg.ProgrammingError:
        raise RuntimeError(
            "Configuração de conexão PostgreSQL inválida; verifique "
            "DATABASE_URL, PG_* ou DB_*."
        ) from None

    conexao = None
    try:
        conexao = psycopg.connect(conninfo)
        return conexao
    except Exception:
        if conexao is not None and not conexao.closed:
            conexao.close()
        raise
