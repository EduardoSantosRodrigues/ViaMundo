import base64
import io
from datetime import datetime

import pytest
from PIL import Image
from psycopg.errors import UniqueViolation
from werkzeug.datastructures import FileStorage
from werkzeug.security import check_password_hash

import app as viamundo


class FakeCursor:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.query = ""
        self.params = ()

    def execute(self, query, params=()):
        self.query = query
        self.params = params

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def close(self):
        pass


class FakeConnection:
    def __init__(self, rows=None):
        self.fake_cursor = FakeCursor(rows)
        self.committed = False
        self.closed = False
        self.rolled_back = False

    def cursor(self, row_factory=None):
        return self.fake_cursor

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


class FakeStorageBucket:
    def __init__(self):
        self.uploads = []
        self.removed = []
        self.removal_after_commit = []
        self.fail_upload = False
        self.fail_remove = False
        self.connection = None

    def upload(self, path, file, file_options=None):
        if self.fail_upload:
            raise RuntimeError("Storage upload failed")
        self.uploads.append({
            "path": path,
            "file": file,
            "file_options": file_options,
        })
        return {"Key": path}

    def get_public_url(self, path):
        return f"https://storage.example/public/{path}"

    def remove(self, paths):
        if self.fail_remove:
            raise RuntimeError("Storage removal failed")
        self.removed.extend(paths)
        self.removal_after_commit.append(
            self.connection.committed if self.connection else None
        )
        return [{"name": path} for path in paths]


class FakeStorage:
    def __init__(self, bucket):
        self.bucket = bucket
        self.requested_bucket = None

    def from_(self, bucket_name):
        self.requested_bucket = bucket_name
        return self.bucket


class FakeSupabase:
    def __init__(self, bucket):
        self.storage = FakeStorage(bucket)


class UploadCursor(FakeCursor):
    def __init__(self):
        super().__init__()
        self.queries = []

    def execute(self, query, params=()):
        super().execute(query, params)
        self.queries.append((query, params))
        if query.strip().startswith("SELECT id") and "FROM categorias" in query:
            self.rows = [(3,)]
        elif query.strip().startswith("INSERT INTO pontos_turisticos"):
            self.rows = [(41,)]


class UploadConnection(FakeConnection):
    def __init__(self):
        super().__init__()
        self.fake_cursor = UploadCursor()


class DetailCursor(FakeCursor):
    def __init__(self):
        super().__init__()
        self.result = None

    def execute(self, query, params=()):
        super().execute(query, params)
        if "FROM pontos_turisticos p" in query:
            self.result = {
                "id": 44,
                "nome": "Destino aprovado",
                "descricao": "Descricao do destino",
                "foto": "destino.png",
                "estado": "SP",
                "cidade": "Sao Paulo",
                "latitude": -23.55,
                "longitude": -46.63,
                "categoria": "Cultura"
            }
        elif "COUNT(*) AS total_avaliacoes" in query:
            self.result = {
                "total_avaliacoes": 1,
                "media_estrelas": 4.0
            }
        elif "INNER JOIN usuarios" in query:
            self.result = [{
                "estrelas": 4,
                "comentario": "Muito bom",
                "criado_em": datetime(2026, 1, 2),
                "nome_usuario": "Viajante"
            }]
        else:
            self.result = None

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.result or []


class DetailConnection(FakeConnection):
    def __init__(self):
        super().__init__()
        self.fake_cursor = DetailCursor()


class RatingCursor(FakeCursor):
    def __init__(self, duplicate=False):
        super().__init__()
        self.duplicate = duplicate

    def execute(self, query, params=()):
        super().execute(query, params)
        consulta = " ".join(query.split())
        if consulta.startswith("SELECT id FROM pontos_turisticos"):
            self.rows = [(6,)]
        elif consulta.startswith("INSERT INTO avaliacoes") and self.duplicate:
            raise UniqueViolation("Duplicate review")
        else:
            self.rows = []


class RatingConnection(FakeConnection):
    def __init__(self, duplicate=False):
        super().__init__()
        self.fake_cursor = RatingCursor(duplicate=duplicate)


class CategoryCursor(FakeCursor):
    def __init__(self):
        super().__init__()
        self.category = {"id": 3, "nome": "Natureza"}

    def execute(self, query, params=()):
        super().execute(query, params)
        consulta = " ".join(query.split())
        if consulta.startswith("SELECT id, nome FROM categorias WHERE id"):
            self.rows = [self.category] if self.category else []
        elif consulta.startswith("SELECT id, nome FROM categorias ORDER BY"):
            self.rows = [self.category] if self.category else []
        elif consulta.startswith("SELECT 1 FROM ponto_categoria"):
            self.rows = []
        elif consulta.startswith("INSERT INTO categorias"):
            self.rows = [(4,)]
            self.category = {"id": 4, "nome": params[0]}
        elif consulta.startswith("UPDATE categorias SET nome"):
            self.category["nome"] = params[0]
            self.rows = []
        elif consulta.startswith("DELETE FROM categorias"):
            self.category = None
            self.rows = []


class CategoryConnection(FakeConnection):
    def __init__(self):
        super().__init__()
        self.fake_cursor = CategoryCursor()


class PointUpdateCursor(FakeCursor):
    def __init__(self):
        super().__init__()
        self.executed = []

    def execute(self, query, params=()):
        super().execute(query, params)
        self.executed.append((query, params))
        consulta = " ".join(query.split())
        if consulta.startswith("SELECT usuario_id, nome"):
            self.rows = [{
                "usuario_id": 7,
                "nome": "Ponto antigo",
                "descricao": "Descricao antiga",
                "uf": "SP",
                "cidade": "Sao Paulo",
                "codigo_ibge": 3550308,
                "latitude": -23.5,
                "longitude": -46.6
            }]
        elif consulta.startswith("SELECT c.nome, c.id FROM ponto_categoria"):
            self.rows = [{"nome": "Natureza", "id": 3}]
        elif consulta.startswith("SELECT id FROM categorias WHERE nome"):
            self.rows = [{"id": 3}]
        else:
            self.rows = []


class PointUpdateConnection(FakeConnection):
    def __init__(self):
        super().__init__()
        self.fake_cursor = PointUpdateCursor()


class PointDeleteCursor(FakeCursor):
    def __init__(self, shared_reference=False):
        super().__init__()
        self.shared_reference = shared_reference

    def execute(self, query, params=()):
        super().execute(query, params)
        consulta = " ".join(query.split())
        if consulta.startswith("SELECT foto FROM pontos_turisticos"):
            self.rows = [("foto-teste.png",)]
        elif consulta.startswith("SELECT 1 FROM pontos_turisticos WHERE foto"):
            self.rows = [("outro ponto",)] if self.shared_reference else []
        else:
            self.rows = []


class PointDeleteConnection(FakeConnection):
    def __init__(self, shared_reference=False):
        super().__init__()
        self.fake_cursor = PointDeleteCursor(shared_reference=shared_reference)


class FailingUploadCursor(UploadCursor):
    def execute(self, query, params=()):
        if query.strip().startswith("INSERT INTO ponto_categoria"):
            raise UniqueViolation("Failed relationship insert")
        super().execute(query, params)


class FailingUploadConnection(UploadConnection):
    def __init__(self):
        super().__init__()
        self.fake_cursor = FailingUploadCursor()


class ReviewAdminCursor(FakeCursor):
    def __init__(self, review_exists=True):
        super().__init__()
        self.review_exists = review_exists

    def execute(self, query, params=()):
        super().execute(query, params)
        consulta = " ".join(query.split())
        if "FROM avaliacoes" in consulta and "JOIN pontos_turisticos" in consulta:
            self.rows = [{
                "id": 10,
                "estrelas": 5,
                "comentario": "Excelente destino",
                "criado_em": datetime(2026, 1, 2),
                "nome_usuario": "Viajante",
                "nome_ponto": "Destino aprovado"
            }]
        elif consulta.startswith("SELECT id FROM avaliacoes"):
            self.rows = [(10,)] if self.review_exists else []
        else:
            self.rows = []


class ReviewAdminConnection(FakeConnection):
    def __init__(self, review_exists=True):
        super().__init__()
        self.fake_cursor = ReviewAdminCursor(review_exists=review_exists)


class UserStoreConnection:
    def __init__(self):
        self.users = {}
        self.next_id = 1
        self.current_cursor = None
        self.closed = False

    def cursor(self, row_factory=None):
        self.current_cursor = UserStoreCursor(self)
        return self.current_cursor

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        self.closed = True


class UserStoreCursor:
    def __init__(self, connection):
        self.connection = connection
        self.row = None

    def execute(self, query, params=()):
        if query.strip().startswith("SELECT id, nome, email, senha_hash, perfil"):
            self.row = self.connection.users.get(params[0])
        elif query.strip().startswith("INSERT INTO usuarios"):
            nome, email, senha_hash = params
            if email in self.connection.users:
                raise UniqueViolation("Duplicated email")
            self.connection.users[email] = {
                "id": self.connection.next_id,
                "nome": nome,
                "email": email,
                "senha_hash": senha_hash,
                "perfil": "usuario"
            }
            self.connection.next_id += 1

    def fetchone(self):
        return self.row

    def close(self):
        pass


@pytest.fixture
def supabase_bucket(monkeypatch):
    bucket = FakeStorageBucket()
    monkeypatch.setitem(
        viamundo.app.extensions,
        "supabase",
        FakeSupabase(bucket)
    )
    return bucket


@pytest.fixture
def client(supabase_bucket):
    _ = supabase_bucket
    viamundo.app.config.update(
        TESTING=True,
        WTF_CSRF_ENABLED=False,
        SECRET_KEY="test-only-session-key"
    )
    return viamundo.app.test_client()


def image_bytes(format_name):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color=(20, 120, 80)).save(
        buffer,
        format=format_name
    )
    return buffer.getvalue()


def test_public_smoke_pages_and_status(client, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    assert client.get("/").status_code == 200
    assert client.get("/explorar").status_code == 200
    status = client.get("/api/status")
    assert status.status_code == 200
    assert status.get_json()["projeto"] == "ViaMundo"


def test_home_and_explore_expose_public_and_local_image_urls(
    client,
    monkeypatch
):
    ponto = {
        "id": 8,
        "nome": "Destino teste",
        "descricao": "Descricao",
        "foto": "foto.png",
        "uf": "SP",
        "estado": "SP",
        "cidade": "Sao Paulo",
        "latitude": -23.5,
        "longitude": -46.6,
        "categoria": "Natureza",
        "media_estrelas": 4,
        "total_avaliacoes": 1,
    }

    monkeypatch.setattr(
        viamundo,
        "conectar",
        lambda: FakeConnection([ponto.copy()])
    )
    home = client.get("/")
    assert home.status_code == 200
    assert b"https://storage.example/public/foto.png" in home.data
    assert b"/static/uploads/foto.png" in home.data

    monkeypatch.setattr(
        viamundo,
        "conectar",
        lambda: FakeConnection([ponto.copy()])
    )
    explore = client.get("/explorar")
    assert explore.status_code == 200
    assert b"foto_url" in explore.data
    assert b"foto_fallback_url" in explore.data
    assert b"https://storage.example/public/foto.png" in explore.data
    assert b"/static/uploads/foto.png" in explore.data


def test_admin_link_is_visible_only_to_administrators(client, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    visitor_response = client.get("/")
    assert b'href="/admin"' not in visitor_response.data

    with client.session_transaction() as session:
        session["usuario_id"] = 8
        session["usuario_nome"] = "Usuario comum"
        session["usuario_perfil"] = "usuario"

    user_response = client.get("/")
    assert b'href="/admin"' not in user_response.data

    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_nome"] = "Administrador"
        session["usuario_perfil"] = "administrador"

    admin_response = client.get("/")
    assert b'href="/admin"' in admin_response.data


def test_admin_link_appears_in_all_main_navigation_templates(
    client,
    monkeypatch
):
    connection = FakeConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_nome"] = "Administrador"
        session["usuario_perfil"] = "administrador"

    for rota in (
        "/",
        "/explorar",
        "/cadastrar-ponto",
        "/perfil"
    ):
        response = client.get(rota)
        assert response.status_code == 200
        assert b'href="/admin"' in response.data

    with client.session_transaction() as session:
        session["usuario_id"] = 8
        session["usuario_nome"] = "Usuario comum"
        session["usuario_perfil"] = "usuario"

    for rota in (
        "/",
        "/explorar",
        "/cadastrar-ponto",
        "/perfil"
    ):
        response = client.get(rota)
        assert response.status_code == 200
        assert b'href="/admin"' not in response.data


def test_swagger_documents_crud_and_categories(client):
    assert client.get("/apidocs/").status_code == 200
    spec_response = client.get("/apispec_1.json")
    assert spec_response.status_code == 200
    spec = spec_response.get_json()

    point_methods = spec["paths"]["/api/pontos/{id}"]
    assert {"get", "put", "patch", "delete"}.issubset(point_methods)
    category_methods = spec["paths"]["/api/categorias/{id}"]
    assert {"get", "put", "patch", "delete"}.issubset(category_methods)


def test_public_api_filters_and_aggregated_ratings(client, monkeypatch):
    ponto = {
        "id": 8,
        "nome": "Cristo Redentor",
        "descricao": "Monumento",
        "foto": "foto.jpg",
        "estado": "RJ",
        "cidade": "Rio de Janeiro",
        "latitude": -22.9519,
        "longitude": -43.2105,
        "categoria": "Cultura",
        "media_estrelas": 4.5,
        "total_avaliacoes": 2,
        "criado_em": datetime(2026, 1, 1)
    }
    connection = FakeConnection([ponto])
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    response = client.get(
        "/api/pontos?uf=rj&cidade=Rio%20de%20Janeiro&nome=Cristo"
        "&categoria=Cultura&ordenar=avaliacao_desc&limite=10&deslocamento=20"
    )

    assert response.status_code == 200
    result = response.get_json()[0]
    assert result["media_estrelas"] == 4.5
    assert result["total_avaliacoes"] == 2
    assert connection.fake_cursor.params == (
        "Aprovado",
        "RJ",
        "Rio de Janeiro",
        "áàâãäåçéèêëíìîïñóòôõöúùûüýÿ",
        "aaaaaaceeeeiiiinooooouuuuyy",
        "%Cristo%",
        "áàâãäåçéèêëíìîïñóòôõöúùûüýÿ",
        "aaaaaaceeeeiiiinooooouuuuyy",
        "Cultura",
        10,
        20
    )
    assert "GROUP BY ponto_id" in connection.fake_cursor.query
    assert "EXISTS (SELECT 1 FROM ponto_categoria" in connection.fake_cursor.query


def test_approved_destination_details_show_map_and_reviews(
    client,
    monkeypatch
):
    connection = DetailConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    page = client.get("/destino/44")
    assert page.status_code == 200
    assert b'id="mapa-destino"' in page.data
    assert b"Destino aprovado" in page.data
    assert b"Viajante" in page.data
    assert b"1" in page.data
    assert b"https://storage.example/public/destino.png" in page.data
    assert b'data-fallback-src="/static/uploads/destino.png"' in page.data

    api_detail = client.get("/api/pontos/44")
    assert api_detail.status_code == 200
    assert api_detail.get_json()["resumo_avaliacoes"]["media_estrelas"] == 4.0
    assert api_detail.get_json()["avaliacoes"][0]["nome_usuario"] == "Viajante"
    assert api_detail.get_json()["foto"] == "destino.png"
    assert api_detail.get_json()["foto_url"] == (
        "https://storage.example/public/destino.png"
    )
    assert api_detail.get_json()["foto_fallback_url"] == (
        "/static/uploads/destino.png"
    )


def test_point_owner_can_edit_and_admin_can_delete(
    client,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    update_connection = PointUpdateConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: update_connection)
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    update = client.put(
        "/api/pontos/3",
        json={
            "nome": "Ponto atualizado",
            "descricao": "Descricao atualizada",
            "categoria": "Natureza",
            "uf": "SP",
            "cidade": "Sao Paulo",
            "codigo_ibge": 3550308,
            "latitude": -23.51,
            "longitude": -46.61
        }
    )
    assert update.status_code == 200
    assert update.get_json()["status"] == "Pendente"
    assert update_connection.committed
    assert any(
        "status = 'Pendente'" in query
        for query, _ in update_connection.fake_cursor.executed
    )

    upload_folder = tmp_path / "uploads"
    upload_folder.mkdir()
    image_path = upload_folder / "foto-teste.png"
    image_path.write_bytes(b"placeholder")
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(upload_folder))
    delete_connection = PointDeleteConnection()
    supabase_bucket.connection = delete_connection
    monkeypatch.setattr(viamundo, "conectar", lambda: delete_connection)
    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_perfil"] = "administrador"

    deleted = client.delete("/api/pontos/3")
    assert deleted.status_code == 204
    assert delete_connection.committed
    assert image_path.exists()
    assert supabase_bucket.removed == ["foto-teste.png"]
    assert supabase_bucket.removal_after_commit == [True]


def test_admin_delete_keeps_shared_remote_image_and_local_fallback(
    client,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    upload_folder = tmp_path / "uploads"
    upload_folder.mkdir()
    image_path = upload_folder / "foto-teste.png"
    image_path.write_bytes(b"placeholder")
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(upload_folder))

    connection = PointDeleteConnection(shared_reference=True)
    supabase_bucket.connection = connection
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_perfil"] = "administrador"

    deleted = client.post("/admin/excluir/3")

    assert deleted.status_code == 302
    assert connection.committed
    assert image_path.exists()
    assert supabase_bucket.removed == []


def test_categories_have_admin_crud_and_public_reads(client, monkeypatch):
    connection = CategoryConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    listing = client.get("/api/categorias")
    assert listing.status_code == 200
    assert listing.get_json()[0]["nome"] == "Natureza"
    assert client.get("/api/categorias/3").get_json()["id"] == 3

    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_perfil"] = "administrador"

    created = client.post("/api/categorias", json={"nome": "Ecoturismo"})
    assert created.status_code == 201
    assert created.get_json()["nome"] == "Ecoturismo"

    updated = client.patch("/api/categorias/4", json={"nome": "Patrimonio"})
    assert updated.status_code == 200
    assert updated.get_json()["nome"] == "Patrimonio"

    deleted = client.delete("/api/categorias/4")
    assert deleted.status_code == 204


def test_invalid_api_filters_fail_before_database_access(client, monkeypatch):
    monkeypatch.setattr(
        viamundo,
        "conectar",
        lambda: pytest.fail("A consulta não deveria acessar o banco.")
    )
    response = client.get("/api/pontos?ordenar=campo_injetado")
    assert response.status_code == 400
    assert "erro" in response.get_json()


def test_web_point_upload_uses_validated_image_and_ibge_code(
    client,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    connection = UploadConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))

    with client.session_transaction() as session:
        session["usuario_id"] = 5
        session["usuario_perfil"] = "usuario"

    response = client.post(
        "/cadastrar-ponto",
        data={
            "nome": "Parque de teste",
            "descricao": "Um local para validar o formulário.",
            "categoria": "Natureza",
            "estado": "SP",
            "cidade": "Sao Paulo",
            "codigo_ibge": "3550308",
            "latitude": "-23.5",
            "longitude": "-46.6",
            "imagem": (io.BytesIO(image_bytes("PNG")), "parque.png")
        },
        content_type="multipart/form-data"
    )

    assert response.status_code == 302
    assert connection.committed
    with client.session_transaction() as session:
        assert session["_flashes"] == [(
            "success",
            "Seu ponto foi enviado para análise. Ele ficará público após a aprovação."
        )]
    insert = next(
        query for query, _ in connection.fake_cursor.queries
        if query.strip().startswith("INSERT INTO pontos_turisticos")
    )
    params = next(
        params for query, params in connection.fake_cursor.queries
        if query.strip().startswith("INSERT INTO pontos_turisticos")
    )
    assert "codigo_ibge" in insert
    assert 3550308 in params
    assert len(list(tmp_path.iterdir())) == 1
    assert len(supabase_bucket.uploads) == 1
    uploaded_image = supabase_bucket.uploads[0]
    assert uploaded_image["path"] == params[3]
    assert uploaded_image["file"] == image_bytes("PNG")
    assert uploaded_image["file_options"] == {
        "content-type": "image/png",
        "upsert": "false",
    }
    assert viamundo.app.extensions["supabase"].storage.requested_bucket == (
        "viamundo-fotos"
    )


def test_api_point_upload_creates_pending_point_with_base64_image(
    client,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    connection = UploadConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    image = image_bytes("PNG")
    response = client.post(
        "/api/pontos",
        json={
            "nome": "Ponto da API",
            "descricao": "Cadastro pela API",
            "categoria": "Natureza",
            "uf": "SP",
            "cidade": "Sao Paulo",
            "codigo_ibge": 3550308,
            "latitude": -23.5,
            "longitude": -46.6,
            "imagem": base64.b64encode(image).decode("ascii"),
            "tipo_imagem": "image/png"
        }
    )

    assert response.status_code == 201
    assert response.get_json()["status"] == "Pendente"
    assert connection.committed
    assert len(list(tmp_path.iterdir())) == 1
    assert len(supabase_bucket.uploads) == 1
    uploaded_image = supabase_bucket.uploads[0]
    assert uploaded_image["path"] == connection.fake_cursor.queries[1][1][3]
    assert uploaded_image["file"] == image
    assert uploaded_image["file_options"] == {
        "content-type": "image/png",
        "upsert": "false",
    }


def test_web_upload_without_storage_does_not_create_local_or_database_data(
    client,
    monkeypatch,
    tmp_path
):
    monkeypatch.setitem(viamundo.app.extensions, "supabase", None)
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))
    monkeypatch.setattr(
        viamundo,
        "conectar",
        lambda: pytest.fail("Sem Storage, o formulário não deve acessar o banco.")
    )
    with client.session_transaction() as session:
        session["usuario_id"] = 5
        session["usuario_perfil"] = "usuario"

    response = client.post(
        "/cadastrar-ponto",
        data={
            "nome": "Parque de teste",
            "descricao": "Descricao",
            "categoria": "Natureza",
            "estado": "SP",
            "cidade": "Sao Paulo",
            "latitude": "-23.5",
            "longitude": "-46.6",
            "imagem": (io.BytesIO(image_bytes("PNG")), "parque.png")
        },
        content_type="multipart/form-data"
    )

    assert response.status_code == 503
    assert list(tmp_path.iterdir()) == []


def test_api_storage_failure_rolls_back_without_creating_point(
    client,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    connection = UploadConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))
    supabase_bucket.fail_upload = True
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    image = image_bytes("PNG")
    response = client.post(
        "/api/pontos",
        json={
            "nome": "Ponto da API",
            "descricao": "Cadastro pela API",
            "categoria": "Natureza",
            "uf": "SP",
            "cidade": "Sao Paulo",
            "latitude": -23.5,
            "longitude": -46.6,
            "imagem": base64.b64encode(image).decode("ascii"),
            "tipo_imagem": "image/png"
        }
    )

    assert response.status_code == 503
    assert connection.rolled_back
    assert not any(
        query.strip().startswith("INSERT INTO pontos_turisticos")
        for query, _ in connection.fake_cursor.queries
    )
    assert list(tmp_path.iterdir()) == []
    assert supabase_bucket.uploads == []


def test_database_failure_compensates_remote_and_local_upload(
    client,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    connection = FailingUploadConnection()
    supabase_bucket.connection = connection
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    image = image_bytes("PNG")
    response = client.post(
        "/api/pontos",
        json={
            "nome": "Ponto da API",
            "descricao": "Cadastro pela API",
            "categoria": "Natureza",
            "uf": "SP",
            "cidade": "Sao Paulo",
            "latitude": -23.5,
            "longitude": -46.6,
            "imagem": base64.b64encode(image).decode("ascii"),
            "tipo_imagem": "image/png"
        }
    )

    assert response.status_code == 500
    assert connection.rolled_back
    assert len(supabase_bucket.uploads) == 1
    assert supabase_bucket.removed == [supabase_bucket.uploads[0]["path"]]
    assert supabase_bucket.removal_after_commit == [False]
    assert list(tmp_path.iterdir()) == []


def test_point_update_rejects_another_users_record(client, monkeypatch):
    connection = FakeConnection([{
        "usuario_id": 88,
        "nome": "Ponto",
        "descricao": "Descricao",
        "uf": "SP",
        "cidade": "Cidade",
        "codigo_ibge": None,
        "latitude": -20.0,
        "longitude": -40.0
    }])
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    response = client.patch("/api/pontos/3", json={"nome": "Alterado"})
    assert response.status_code == 403


def test_admin_rejection_requires_and_persists_reason(client, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_perfil"] = "administrador"

    invalid = client.post("/admin/rejeitar/3", data={"motivo_rejeicao": " "})
    assert invalid.status_code == 400

    response = client.post(
        "/admin/rejeitar/3",
        data={"motivo_rejeicao": "A localização precisa ser confirmada."}
    )
    assert response.status_code == 302
    assert connection.committed
    assert "motivo_rejeicao = %s" in connection.fake_cursor.query
    assert connection.fake_cursor.params[0] == "A localização precisa ser confirmada."

    approved = client.post("/admin/aprovar/3")
    assert approved.status_code == 302
    assert "motivo_rejeicao = NULL" in connection.fake_cursor.query
    assert connection.fake_cursor.params == (1, 3)


def test_rating_validation_and_unapproved_detail_do_not_expose_data(
    client,
    monkeypatch
):
    connection = FakeConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    invalid_rating = client.post(
        "/destino/3/avaliar",
        data={"estrelas": "6", "comentario": ""}
    )
    assert invalid_rating.status_code == 400

    missing_detail = client.get("/destino/999")
    assert missing_detail.status_code == 404


def test_rating_create_and_duplicate_conflict(client, monkeypatch):
    with client.session_transaction() as session:
        session["usuario_id"] = 7
        session["usuario_perfil"] = "usuario"

    connection = RatingConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)
    created = client.post(
        "/destino/6/avaliar",
        data={"estrelas": "5", "comentario": "Excelente"}
    )
    assert created.status_code == 302
    assert connection.committed

    duplicate_connection = RatingConnection(duplicate=True)
    monkeypatch.setattr(viamundo, "conectar", lambda: duplicate_connection)
    duplicate = client.post(
        "/destino/6/avaliar",
        data={"estrelas": "5", "comentario": "Outra avaliação"}
    )
    assert duplicate.status_code == 409


def test_protected_routes_and_admin_role(client):
    assert client.get("/cadastrar-ponto").status_code == 302
    assert client.post("/api/pontos", json={}).status_code == 401
    assert client.post("/api/categorias", json={"nome": "Cultura"}).status_code == 401

    with client.session_transaction() as session:
        session["usuario_id"] = 2
        session["usuario_nome"] = "Pessoa"
        session["usuario_perfil"] = "usuario"

    assert client.get("/admin").status_code == 403
    assert client.delete("/api/pontos/1").status_code == 403
    assert client.post("/api/categorias", json={"nome": "Cultura"}).status_code == 403


def test_admin_review_listing_and_authorized_deletion(client, monkeypatch):
    connection = ReviewAdminConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_nome"] = "Administrador"
        session["usuario_perfil"] = "administrador"

    page = client.get("/admin")
    assert page.status_code == 200
    assert b"Viajante" in page.data
    assert b"Destino aprovado" in page.data
    assert b"/admin/avaliacoes/10/excluir" in page.data

    deleted = client.post("/admin/avaliacoes/10/excluir")
    assert deleted.status_code == 302
    assert connection.committed
    assert connection.fake_cursor.query.strip().startswith("DELETE FROM avaliacoes")
    assert connection.fake_cursor.params == (10,)


def test_review_deletion_requires_admin_and_existing_review(client, monkeypatch):
    connection = ReviewAdminConnection(review_exists=False)
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    assert client.post("/admin/avaliacoes/10/excluir").status_code == 302

    with client.session_transaction() as session:
        session["usuario_id"] = 2
        session["usuario_perfil"] = "usuario"

    assert client.post("/admin/avaliacoes/10/excluir").status_code == 403

    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_perfil"] = "administrador"

    missing = client.post("/admin/avaliacoes/999/excluir")
    assert missing.status_code == 404


def test_registration_login_duplicate_and_logout(client, monkeypatch):
    connection = UserStoreConnection()
    monkeypatch.setattr(viamundo, "conectar", lambda: connection)

    form = {
        "nome": "Pessoa ViaMundo",
        "email": "pessoa@example.com",
        "senha": "senha-segura-123",
        "confirmar_senha": "senha-segura-123"
    }
    created = client.post("/cadastro", data=form)
    assert created.status_code == 302
    stored_user = connection.users["pessoa@example.com"]
    assert check_password_hash(stored_user["senha_hash"], form["senha"])
    assert stored_user["senha_hash"] != form["senha"]
    assert stored_user["perfil"] == "usuario"

    duplicate = client.post("/cadastro", data=form)
    assert duplicate.status_code == 409

    login = client.post(
        "/login",
        data={"email": form["email"], "senha": form["senha"]}
    )
    assert login.status_code == 302
    with client.session_transaction() as session:
        assert session["usuario_perfil"] == "usuario"

    bad_login = client.post(
        "/login",
        data={"email": form["email"], "senha": "senha-incorreta"}
    )
    assert bad_login.status_code == 401

    assert client.post("/sair").status_code == 302
    with client.session_transaction() as session:
        assert "usuario_id" not in session


@pytest.mark.parametrize(
    ("format_name", "extension", "expected_extension"),
    [
        ("JPEG", "jpg", "jpg"),
        ("PNG", "png", "png"),
        ("WEBP", "webp", "webp")
    ]
)
def test_valid_images_are_verified_and_saved_uniquely(
    format_name,
    extension,
    expected_extension,
    monkeypatch,
    tmp_path,
    supabase_bucket
):
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))
    content = image_bytes(format_name)

    detected_extension = viamundo.validar_conteudo_imagem(content)
    first_name, first_path = viamundo.salvar_imagem(
        FileStorage(stream=io.BytesIO(content), filename=f"foto.{extension}")
    )
    second_name, _ = viamundo.salvar_imagem(
        FileStorage(stream=io.BytesIO(content), filename=f"foto.{extension}")
    )

    assert detected_extension == expected_extension
    assert first_name.endswith(f".{expected_extension}")
    assert first_name != second_name
    assert [upload["path"] for upload in supabase_bucket.uploads] == [
        first_name,
        second_name,
    ]
    assert all(
        upload["file_options"]["content-type"]
        == f"image/{'jpeg' if expected_extension == 'jpg' else expected_extension}"
        for upload in supabase_bucket.uploads
    )
    with open(first_path, "rb") as saved_image:
        assert saved_image.read() == content


def test_invalid_image_content_extension_and_size_are_rejected(monkeypatch, tmp_path):
    monkeypatch.setitem(viamundo.app.config, "UPLOAD_FOLDER", str(tmp_path))

    with pytest.raises(ValueError):
        viamundo.salvar_imagem(
            FileStorage(stream=io.BytesIO(b"not an image"), filename="foto.jpg")
        )
    with pytest.raises(ValueError):
        viamundo.salvar_imagem(
            FileStorage(stream=io.BytesIO(image_bytes("PNG")), filename="foto.jpg")
        )
    with pytest.raises(viamundo.ImagemMuitoGrande):
        viamundo.validar_conteudo_imagem(b"x" * (2 * 1024 * 1024 + 1))


def test_api_create_requires_object_and_rejects_bad_image_without_database(client, monkeypatch):
    monkeypatch.setattr(
        viamundo,
        "conectar",
        lambda: pytest.fail("Dados inválidos não devem acessar o banco.")
    )
    with client.session_transaction() as session:
        session["usuario_id"] = 1
        session["usuario_perfil"] = "usuario"

    invalid_body = client.post("/api/pontos", data="not-json")
    assert invalid_body.status_code == 415
    invalid_payload = client.post("/api/pontos", json={"nome": "Parcial"})
    assert invalid_payload.status_code == 400


def test_csrf_failures_are_reported_without_mutating_data(client):
    old_testing = viamundo.app.config["TESTING"]
    old_csrf = viamundo.app.config["WTF_CSRF_ENABLED"]
    try:
        viamundo.app.config.update(TESTING=False, WTF_CSRF_ENABLED=True)
        response = client.post("/api/categorias", json={"nome": "Nova"})
        assert response.status_code == 401
        assert response.is_json
        assert "erro" in response.get_json()
    finally:
        viamundo.app.config.update(
            TESTING=old_testing,
            WTF_CSRF_ENABLED=old_csrf
        )


def test_api_not_found_is_json(client):
    response = client.get("/api/nao-existe")
    assert response.status_code == 404
    assert response.is_json
    assert "erro" in response.get_json()
