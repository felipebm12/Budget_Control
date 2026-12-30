"""
Testes automatizados para o cálculo e endpoint de período real das despesas
(utilizado pelo filtro 'Todo o Período').
"""
from contextlib import contextmanager
from datetime import date
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

# Variáveis de ambiente simuladas antes de importar config/database/app
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "budget_test")
os.environ.setdefault("DB_USER", "postgres")
os.environ.setdefault("DB_PASSWORD", "test_only_not_real_secret_12345")
os.environ.setdefault("SECRET_KEY", "c" * 64)
os.environ["FLASK_DEBUG"] = "0"
os.environ["FORCE_HTTPS"] = "1"
os.environ["SESSION_COOKIE_SECURE"] = "1"
os.environ["ALLOWED_ORIGINS"] = "https://painel.empresa.com.br"
os.environ["MAX_CONTENT_LENGTH"] = "524288"
os.environ["RATE_LIMIT_PG_FALLBACK"] = "0"
os.environ["RECAPTCHA_ENABLED"] = "0"

REPO_DIR = Path(__file__).resolve().parent.parent
APP_DIR = REPO_DIR / "python sections"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import app as app_module  # noqa: E402
import database  # noqa: E402


class _FakeCursor:
    def __init__(self, row):
        self._row = row
        self.executions = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, sql, params=None):
        self.executions.append((sql, params))

    def fetchone(self):
        return self._row


class _FakeConnection:
    def __init__(self, row):
        self.cursor_obj = _FakeCursor(row)

    def cursor(self):
        return self.cursor_obj


class PeriodoDespesasTestSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.user_hash = database._hash_senha("LeituraForte#2026")

    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module._rate_limit_buckets.clear()
        app_module._lockout_mem_buckets.clear()
        self.client = app_module.app.test_client()
        self.https_url = "https://app.budgetcontrol.local"
        self.user_row = {
            "id": 42,
            "username": "leitor",
            "nome_completo": "Usuário Somente Leitura",
            "email": "leitor@empresa.local",
            "telefone": "",
            "email_confirmado": True,
            "supabase_auth_id": "",
            "senha_hash": self.user_hash,
            "tipo": "usuario",
            "ativo": True,
            "permissoes": {
                "despesas_criar": False,
                "despesas_editar": False,
                "despesas_excluir": False,
            },
            "session_version": 1,
        }

    def _autenticar(self, row: dict, senha: str) -> None:
        with patch.object(database, "preaquecer_pool_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp_get = self.client.get("/login", base_url=self.https_url)
        self.assertEqual(resp_get.status_code, 200)
        with self.client.session_transaction(base_url=self.https_url) as sess:
            csrf = sess.get("_csrf_token")

        with patch.object(database, "buscar_usuario_por_username", return_value=row), \
             patch.object(database, "buscar_usuario_por_username_por_id", return_value=row), \
             patch.object(database, "atualizar_ultimo_acesso_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp_post = self.client.post(
                "/login",
                data={"username": row["username"], "senha": senha, "_csrf_token": csrf},
                base_url=self.https_url,
            )
        self.assertEqual(resp_post.status_code, 302)

    def _patch_conn(self, row):
        conn = _FakeConnection(row)

        @contextmanager
        def fake_get_db_connection():
            yield conn

        return conn, patch.object(database, "get_db_connection", fake_get_db_connection)

    def test_buscar_periodo_multiplas_despesas(self):
        conn, ctx = self._patch_conn((date(2024, 3, 15), date(2026, 12, 28)))
        with ctx:
            resultado = database.buscar_periodo_despesas()

        self.assertEqual(
            resultado,
            {
                "data_inicio": "2024-03-15",
                "data_fim": "2026-12-28",
                "possui_despesas": True,
            },
        )
        sql, params = conn.cursor_obj.executions[0]
        self.assertIn("MIN(data_compra)", sql)
        self.assertIn("MAX(data_compra)", sql)
        self.assertIn("FROM despesas", sql)
        self.assertIsNone(params)

    def test_buscar_periodo_despesa_unica(self):
        _conn, ctx = self._patch_conn((date(2026, 6, 10), date(2026, 6, 10)))
        with ctx:
            resultado = database.buscar_periodo_despesas()

        self.assertEqual(
            resultado,
            {
                "data_inicio": "2026-06-10",
                "data_fim": "2026-06-10",
                "possui_despesas": True,
            },
        )

    def test_buscar_periodo_sem_despesas(self):
        _conn, ctx = self._patch_conn((None, None))
        with ctx:
            resultado = database.buscar_periodo_despesas()

        self.assertEqual(
            resultado,
            {
                "data_inicio": None,
                "data_fim": None,
                "possui_despesas": False,
            },
        )

    def test_api_despesas_periodo_exige_autenticacao(self):
        resp = self.client.get("/api/despesas/periodo", base_url=self.https_url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])

    def test_api_despesas_periodo_usuario_autenticado_com_despesas(self):
        self._autenticar(self.user_row, "LeituraForte#2026")
        retorno = {
            "data_inicio": "2024-03-15",
            "data_fim": "2026-12-28",
            "possui_despesas": True,
        }
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row), \
             patch.object(database, "buscar_periodo_despesas", return_value=retorno):
            resp = self.client.get("/api/despesas/periodo", base_url=self.https_url)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), retorno)
        self.assertIn("no-store", resp.headers.get("Cache-Control", ""))

    def test_api_despesas_periodo_sem_despesas(self):
        self._autenticar(self.user_row, "LeituraForte#2026")
        retorno = {
            "data_inicio": None,
            "data_fim": None,
            "possui_despesas": False,
        }
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row), \
             patch.object(database, "buscar_periodo_despesas", return_value=retorno):
            resp = self.client.get("/api/despesas/periodo", base_url=self.https_url)

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), retorno)

    def test_api_despesas_periodo_erro_banco_nao_vaza_detalhes(self):
        self._autenticar(self.user_row, "LeituraForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row), \
             patch.object(database, "buscar_periodo_despesas", side_effect=RuntimeError("detalhe interno postgres://secret")):
            resp = self.client.get("/api/despesas/periodo", base_url=self.https_url)

        self.assertEqual(resp.status_code, 500)
        payload = resp.get_json()
        self.assertEqual(payload, {"erro": "Falha ao consultar o período das despesas."})
        self.assertNotIn("secret", str(payload))


if __name__ == "__main__":
    unittest.main()
