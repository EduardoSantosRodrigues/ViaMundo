
import os
import mysql.connector
from dotenv import load_dotenv

# Carrega as informações do arquivo .env
load_dotenv()

# Conecta ao banco de dados
def conectar():
    ambiente = os.getenv("APP_ENV", "development").strip().lower()
    nomes_obrigatorios = ("DB_HOST", "DB_USER", "DB_NAME")
    ausentes = [nome for nome in nomes_obrigatorios if not os.getenv(nome)]
    if ambiente == "production" and not os.getenv("DB_PASSWORD"):
        ausentes.append("DB_PASSWORD")
    if ausentes:
        raise RuntimeError(
            "Configure as variáveis de banco obrigatórias: "
            + ", ".join(ausentes)
        )

    try:
        porta = int(os.getenv("DB_PORT", "3306"))
    except ValueError as erro:
        raise RuntimeError("DB_PORT deve ser um número inteiro.") from erro

    configuracao = {
        "host": os.getenv("DB_HOST"),
        "port": porta,
        "user": os.getenv("DB_USER"),
        "password": os.getenv("DB_PASSWORD", ""),
        "database": os.getenv("DB_NAME"),
        "connection_timeout": 10
    }

    if ambiente == "production":
        certificado_ca = os.getenv("DB_SSL_CA")
        if not certificado_ca:
            raise RuntimeError(
                "Configure DB_SSL_CA com o caminho do certificado CA do MySQL em produção."
            )
        configuracao.update({
            "ssl_ca": certificado_ca,
            "ssl_verify_cert": True,
            "ssl_verify_identity": True
        })

    conexao = mysql.connector.connect(**configuracao)

    return conexao
