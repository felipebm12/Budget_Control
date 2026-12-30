"""
Suíte automatizada de testes de segurança — BudgetControl SaaS.

Executa verificações defensivas usando o Flask Test Client com mocks de banco,
cobrindo HTTPS, cabeçalhos HTTP, cookies, autenticação, CSRF, CORS, RBAC,
rate limiting, Open Redirect, XSS, validação de upload (magic bytes),
whitelist de /fonts, validação server-side, limites de payload, hash bcrypt
e sanitização contra CSV Formula Injection.
"""
import base64
from contextlib import contextmanager
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

# Variáveis de ambiente simuladas em perfil de produção (antes de importar config/app)
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "budget_test")
os.environ.setdefault("DB_USER", "postgres")
os.environ.setdefault("DB_PASSWORD", "test_only_not_real_secret_12345")
os.environ.setdefault("SECRET_KEY", "a" * 64)
os.environ["FLASK_DEBUG"] = "0"
os.environ["FORCE_HTTPS"] = "1"
os.environ["SESSION_COOKIE_SECURE"] = "1"
os.environ["ALLOWED_ORIGINS"] = "https://painel.empresa.com.br"
os.environ["MAX_CONTENT_LENGTH"] = "524288"  # 512 KB para teste de 413
os.environ["RATE_LIMIT_PG_FALLBACK"] = "0"
os.environ["RECAPTCHA_ENABLED"] = "0"

REPO_DIR = Path(__file__).resolve().parent.parent
APP_DIR = REPO_DIR / "python sections"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import config  # noqa: E402
import database  # noqa: E402
import app as app_module  # noqa: E402


class SecurityVerificationSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_hash = database._hash_senha("AdminForte#2026")
        cls.user_hash = database._hash_senha("UsuarioForte#2026")

    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module._rate_limit_buckets.clear()
        app_module._lockout_mem_buckets.clear()
        self.client = app_module.app.test_client()
        self.https_url = "https://app.budgetcontrol.local"
        self.http_url = "http://app.budgetcontrol.local"

        self.admin_row = {
            "id": 1,
            "username": "admin",
            "nome_completo": "Administrador",
            "email": "admin@empresa.local",
            "telefone": "",
            "email_confirmado": True,
            "supabase_auth_id": "",
            "senha_hash": self.admin_hash,
            "tipo": "admin",
            "ativo": True,
            "permissoes": {},
            "session_version": 1,
        }
        self.user_row = {
            "id": 2,
            "username": "analista",
            "nome_completo": "Analista Comum",
            "email": "analista@empresa.local",
            "senha_hash": self.user_hash,
            "tipo": "usuario",
            "ativo": True,
            "permissoes": {"despesas_criar": True, "despesas_editar": False, "despesas_excluir": False},
            "session_version": 1,
        }

    def _obter_csrf(self) -> str:
        with patch.object(database, "preaquecer_pool_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp = self.client.get("/login", base_url=self.https_url)
        self.assertEqual(resp.status_code, 200)
        with self.client.session_transaction(base_url=self.https_url) as sess:
            return sess.get("_csrf_token")

    def _autenticar(self, row: dict, senha: str) -> str:
        csrf = self._obter_csrf()
        with patch.object(database, "buscar_usuario_por_username", return_value=row), \
             patch.object(database, "buscar_usuario_por_username_por_id", return_value=row), \
             patch.object(database, "atualizar_ultimo_acesso_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp = self.client.post(
                "/login",
                data={"username": row["username"], "senha": senha, "_csrf_token": csrf},
                base_url=self.https_url,
            )
        self.assertEqual(resp.status_code, 302)
        with self.client.session_transaction(base_url=self.https_url) as sess:
            novo_csrf = sess.get("_csrf_token")
        self.assertNotEqual(csrf, novo_csrf)
        return novo_csrf

    def test_01_force_https_redirect(self):
        resp = self.client.get("/login", base_url=self.http_url)
        self.assertEqual(resp.status_code, 301)
        self.assertTrue(resp.headers["Location"].startswith("https://"))

    def test_02_security_headers_and_cookies(self):
        with patch.object(database, "preaquecer_pool_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp = self.client.get("/login", base_url=self.https_url)
        self.assertEqual(resp.status_code, 200)
        for header, expected in [
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "strict-origin-when-cross-origin"),
            ("Cross-Origin-Opener-Policy", "same-origin"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            ("X-Permitted-Cross-Domain-Policies", "none"),
        ]:
            self.assertEqual(resp.headers.get(header), expected, f"Header ausente/divergente: {header}")
        self.assertIn("max-age=31536000", resp.headers.get("Strict-Transport-Security", ""))
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self';", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertIn("no-store", resp.headers.get("Cache-Control", ""))
        cookies = resp.headers.getlist("Set-Cookie")
        self.assertTrue(any("HttpOnly" in c and "Secure" in c and "SameSite=Lax" in c for c in cookies))

    def test_03_unauthenticated_blocked(self):
        resp_index = self.client.get("/", base_url=self.https_url)
        self.assertEqual(resp_index.status_code, 302)
        self.assertIn("/login", resp_index.headers["Location"])

        resp_api = self.client.get("/api/usuarios", base_url=self.https_url)
        self.assertEqual(resp_api.status_code, 302)

    def test_04_csrf_blocks_missing_or_wrong_token(self):
        csrf = self._autenticar(self.admin_row, "AdminForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row):
            r_missing = self.client.post("/api/setores", json={"nome": "TI"}, base_url=self.https_url)
            self.assertEqual(r_missing.status_code, 403)
            r_wrong = self.client.post(
                "/api/setores",
                json={"nome": "TI"},
                headers={"X-CSRF-Token": "token_falso"},
                base_url=self.https_url,
            )
            self.assertEqual(r_wrong.status_code, 403)
            self.assertTrue(len(csrf) >= 32)

    def test_05_logout_blocks_get_csrf(self):
        self._autenticar(self.user_row, "UsuarioForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row):
            r_get = self.client.get("/logout", base_url=self.https_url)
            self.assertEqual(r_get.status_code, 405)

    def test_05b_logout_revokes_all_sessions_and_rejects_replayed_cookie(self):
        csrf = self._autenticar(self.user_row, "UsuarioForte#2026")
        cookie_antigo = self.client.get_cookie("session", domain="app.budgetcontrol.local").value
        usuario_atual = dict(self.user_row)

        def revogar_sessoes(user_id):
            self.assertEqual(user_id, self.user_row["id"])
            usuario_atual["session_version"] += 1
            return usuario_atual["session_version"]

        with patch.object(database, "buscar_usuario_por_username_por_id", side_effect=lambda _: dict(usuario_atual)), \
             patch.object(database, "revogar_sessoes_usuario", side_effect=revogar_sessoes) as mock_revogar:
            resposta_logout = self.client.post(
                "/logout",
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            cliente_com_sessao_antiga = app_module.app.test_client()
            cliente_com_sessao_antiga.set_cookie(
                "session", cookie_antigo, domain="app.budgetcontrol.local"
            )
            resposta_replay = cliente_com_sessao_antiga.get(
                "/api/setores", base_url=self.https_url
            )

        self.assertEqual(resposta_logout.status_code, 302)
        self.assertEqual(resposta_replay.status_code, 302)
        self.assertIn("/login", resposta_replay.headers["Location"])
        mock_revogar.assert_called_once_with(self.user_row["id"])

    def test_05c_explicit_database_transaction_commits_and_rolls_back(self):
        class FakeConnection:
            def __init__(self):
                self.autocommit = True
                self.commits = 0
                self.rollbacks = 0

            def commit(self):
                self.commits += 1

            def rollback(self):
                self.rollbacks += 1

        conn = FakeConnection()

        @contextmanager
        def fake_get_db_connection():
            yield conn

        with patch.object(database, "get_db_connection", fake_get_db_connection):
            with database._get_db_transaction():
                self.assertFalse(conn.autocommit)
            self.assertTrue(conn.autocommit)
            self.assertEqual(conn.commits, 1)

            with self.assertRaisesRegex(RuntimeError, "falha simulada"):
                with database._get_db_transaction():
                    self.assertFalse(conn.autocommit)
                    raise RuntimeError("falha simulada")
            self.assertTrue(conn.autocommit)
            self.assertEqual(conn.rollbacks, 1)

    def test_05d_session_revocation_increments_account_version(self):
        class FakeCursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def execute(self, sql, params):
                self.sql = sql
                self.params = params

            def fetchone(self):
                return (2,)

        class FakeConnection:
            def __init__(self):
                self.fake_cursor = FakeCursor()

            def cursor(self):
                return self.fake_cursor

        conn = FakeConnection()

        @contextmanager
        def fake_get_db_connection():
            yield conn

        with patch.object(database, "get_db_connection", fake_get_db_connection), \
             patch.object(database, "_garantir_coluna_permissoes"), \
             patch.object(database, "invalidar_cache_usuario") as mock_invalidar:
            nova_versao = database.revogar_sessoes_usuario(42)

        self.assertEqual(nova_versao, 2)
        self.assertIn("session_version = COALESCE(session_version, 1) + 1", conn.fake_cursor.sql)
        self.assertEqual(conn.fake_cursor.params, (42,))
        mock_invalidar.assert_called_once_with(42)

    def test_05e_logout_clears_local_cookie_when_database_revocation_fails(self):
        csrf = self._autenticar(self.user_row, "UsuarioForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row), \
             patch.object(database, "revogar_sessoes_usuario", side_effect=RuntimeError("database offline")):
            resposta = self.client.post(
                "/logout",
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )

        self.assertEqual(resposta.status_code, 503)
        self.assertIsNone(self.client.get_cookie("session", domain="app.budgetcontrol.local"))

    def test_05f_reset_token_is_consumed_once_across_concurrent_requests(self):
        lock = threading.Lock()
        estado = {"consumido": False, "senhas_atualizadas": 0}
        resultados = []

        class FakeCursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def execute(self, sql, _params=None):
                self.row = None
                if "SELECT v.id, u.id" in sql:
                    if not estado["consumido"]:
                        self.row = (7, 2, "analista", "Analista", "analista@empresa.local", "")
                elif "UPDATE verificacoes_conta_otp" in sql:
                    estado["consumido"] = True
                elif "UPDATE usuarios" in sql:
                    estado["senhas_atualizadas"] += 1
                    self.row = (2, 2)

            def fetchone(self):
                return self.row

        class FakeConnection:
            def __init__(self):
                self.autocommit = True

            def cursor(self):
                return FakeCursor()

            def commit(self):
                return None

            def rollback(self):
                return None

        @contextmanager
        def fake_get_db_connection():
            with lock:
                yield FakeConnection()

        def consume():
            try:
                database.consumir_reset_token_otp_e_redefinir_senha(
                    "test-token-for-concurrent-use", "NovaSenhaForte#2026"
                )
                resultados.append("sucesso")
            except ValueError:
                resultados.append("rejeitado")

        with patch.object(database, "get_db_connection", fake_get_db_connection), \
             patch.object(database, "_garantir_coluna_permissoes"), \
             patch.object(database, "_hash_senha", return_value="hash-de-teste"), \
             patch.object(database, "invalidar_cache_usuario"):
            threads = [threading.Thread(target=consume) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertCountEqual(resultados, ["sucesso", "rejeitado"])
        self.assertEqual(estado["senhas_atualizadas"], 1)

    def test_05g_default_proxy_policy_ignores_untrusted_forwarded_headers(self):
        self.assertEqual(config.TRUSTED_PROXY_COUNT, 0)
        from flask import request, request_started

        observado = {}

        def capturar_request(_sender, **_kwargs):
            observado.update(
                ip=request.remote_addr,
                esquema=request.scheme,
                host=request.host,
            )

        request_started.connect(capturar_request, app_module.app, weak=False)
        try:
            with patch.object(database, "preaquecer_pool_async"), \
                 patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
                resposta = app_module.app.test_client().get(
                    "/login",
                    base_url="http://app.budgetcontrol.local",
                    headers={
                        "X-Forwarded-For": "198.51.100.23",
                        "X-Forwarded-Proto": "https",
                        "X-Forwarded-Host": "supplied.example",
                    },
                )
        finally:
            request_started.disconnect(capturar_request, app_module.app)

        self.assertEqual(resposta.status_code, 301)
        self.assertEqual(observado, {
            "ip": "127.0.0.1",
            "esquema": "http",
            "host": "app.budgetcontrol.local",
        })

    def test_05h_report_intervals_are_bounded_before_database_access(self):
        inicio, fim = app_module._validar_intervalo_datas("2020-01-01", "2030-01-01")
        self.assertEqual((inicio, fim), ("2020-01-01", "2030-01-01"))
        with self.assertRaises(ValueError):
            app_module._validar_intervalo_datas("2020-01-01", "2030-01-02")
        with self.assertRaises(ValueError):
            app_module._validar_intervalo_datas("2030-01-02", "2030-01-01")
        with self.assertRaises(ValueError):
            app_module._validar_intervalo_datas("0001-01-01", "9999-12-31")

        self._autenticar(self.admin_row, "AdminForte#2026")
        intervalos = "data_inicio=0001-01-01&data_fim=9999-12-31"
        endpoints = (
            "/api/despesas?" + intervalos,
            "/api/dados?" + intervalos,
            "/api/exportar-pdf?" + intervalos,
            "/api/exportar-csv?" + intervalos,
        )
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "buscar_despesas_periodo") as buscar_despesas, \
             patch.object(database, "buscar_dados_periodo") as buscar_dados:
            respostas = [self.client.get(path, base_url=self.https_url) for path in endpoints]

        self.assertEqual([resposta.status_code for resposta in respostas], [400, 400, 400, 400])
        buscar_despesas.assert_not_called()
        buscar_dados.assert_not_called()

    def test_05i_detailed_reports_reject_more_than_maximum_rows(self):
        self._autenticar(self.admin_row, "AdminForte#2026")
        com_excesso = [None] * (database.MAX_DESPESAS_POR_CONSULTA + 1)
        paths = (
            "/api/despesas",
            "/api/exportar-csv",
            "/api/exportar-pdf?visao=detalhada",
        )
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "buscar_despesas_periodo", return_value=com_excesso):
            respostas = [self.client.get(path, base_url=self.https_url) for path in paths]

        self.assertEqual([resposta.status_code for resposta in respostas], [422, 422, 422])
        self.assertTrue(all("10.000" in resposta.get_json()["erro"] for resposta in respostas))

    def test_05j_report_queries_use_local_timeout_and_bounded_detail_limit(self):
        class FakeCursor:
            def __init__(self):
                self.executions = []

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def execute(self, sql, params=None):
                self.executions.append((sql, params))

            def fetchall(self):
                return []

        class FakeConnection:
            def __init__(self):
                self.autocommit = True
                self.fake_cursor = FakeCursor()
                self.commits = 0
                self.rollbacks = 0

            def cursor(self):
                return self.fake_cursor

            def commit(self):
                self.commits += 1

            def rollback(self):
                self.rollbacks += 1

        conn = FakeConnection()

        @contextmanager
        def fake_get_db_connection():
            yield conn

        with patch.object(database, "get_db_connection", fake_get_db_connection), \
             patch.object(database, "_garantir_coluna_setor_destino"):
            database.buscar_dados_periodo("2026-01-01", "2026-12-31")
            database.buscar_despesas_periodo("2026-01-01", "2026-12-31")

        summary_timeout_sql, summary_timeout_params = conn.fake_cursor.executions[0]
        summary_sql, _summary_params = conn.fake_cursor.executions[1]
        detail_timeout_sql, detail_timeout_params = conn.fake_cursor.executions[2]
        detail_sql, detail_params = conn.fake_cursor.executions[3]
        self.assertIn("set_config('statement_timeout'", summary_timeout_sql)
        self.assertIn("set_config('statement_timeout'", detail_timeout_sql)
        self.assertEqual(summary_timeout_params, ("15000ms",))
        self.assertEqual(detail_timeout_params, ("15000ms",))
        self.assertIn("generate_series", summary_sql)
        self.assertIn("LIMIT %s", detail_sql)
        self.assertEqual(detail_params[-1], database.MAX_DESPESAS_POR_CONSULTA + 1)
        self.assertTrue(conn.autocommit)
        self.assertEqual(conn.commits, 2)

    def test_06_cors_blocks_unauthorized_origin_and_allows_whitelist(self):
        self._autenticar(self.admin_row, "AdminForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "buscar_setores", return_value=[]):
            r_evil = self.client.get(
                "/api/setores",
                headers={"Origin": "https://atacante.evil.com"},
                base_url=self.https_url,
            )
            self.assertEqual(r_evil.status_code, 403)
            self.assertNotIn("Access-Control-Allow-Origin", r_evil.headers)

            r_ok = self.client.get(
                "/api/setores",
                headers={"Origin": "https://painel.empresa.com.br"},
                base_url=self.https_url,
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.headers.get("Access-Control-Allow-Origin"), "https://painel.empresa.com.br")

    def test_07_rbac_blocks_privilege_escalation(self):
        csrf = self._autenticar(self.user_row, "UsuarioForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row):
            r_users = self.client.get("/api/usuarios", base_url=self.https_url)
            self.assertEqual(r_users.status_code, 403)

            r_clear = self.client.delete(
                "/api/despesas/limpar-todas",
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_clear.status_code, 403)

            r_brand = self.client.put(
                "/api/configuracao-empresa",
                json={"nome_empresa": "Hacked Corp", "icone_tipo": "preset", "icone_preset": "cifrao"},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_brand.status_code, 403)

            r_del_desp = self.client.delete(
                "/api/despesas/99",
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_del_desp.status_code, 403)

    def test_08_login_rate_limiting(self):
        csrf = self._obter_csrf()
        with patch.object(database, "buscar_usuario_por_username", return_value=None), \
             patch.object(database, "verificar_senha_dummy"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            statuses = []
            for _ in range(7):
                r = self.client.post(
                    "/login",
                    data={"username": "alvo_brute", "senha": "errada", "_csrf_token": csrf},
                    base_url=self.https_url,
                )
                statuses.append(r.status_code)
        self.assertEqual(statuses[:6], [200] * 6)
        self.assertEqual(statuses[6], 429)

    def test_09_open_redirect_blocked(self):
        for bad_next in ["https://evil.com/phish", "//evil.com", "/\\evil.com", "javascript:alert(1)"]:
            self.assertFalse(app_module._url_redirecionamento_segura(bad_next))
        self.assertTrue(app_module._url_redirecionamento_segura("/"))

    def test_10_xss_escaped_in_login_template(self):
        cfg_xss = {
            "nome_empresa": "<script>alert('xss')</script>",
            "icone_tipo": "preset",
            "icone_preset": "cifrao",
            "icone_imagem": None,
        }
        with patch.object(database, "preaquecer_pool_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=cfg_xss):
            resp = self.client.get("/login", base_url=self.https_url)
        html_body = resp.get_data(as_text=True)
        self.assertNotIn("<script>alert('xss')</script>", html_body)
        self.assertIn("&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;", html_body)

    def test_11_upload_magic_bytes_validation(self):
        fake_png = "data:image/png;base64," + base64.b64encode(b"<svg onload=alert(1)>").decode()
        with self.assertRaises(ValueError):
            database._validar_imagem_logo_data_url(fake_png)

        real_png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32).decode()
        self.assertEqual(database._validar_imagem_logo_data_url(real_png), real_png)

        real_webp = "data:image/webp;base64," + base64.b64encode(b"RIFF\x10\x00\x00\x00WEBP" + b"\x00" * 8).decode()
        self.assertEqual(database._validar_imagem_logo_data_url(real_webp), real_webp)

    def test_12_fonts_extension_whitelist_and_traversal(self):
        r_txt = self.client.get("/fonts/OFL.txt", base_url=self.https_url)
        self.assertEqual(r_txt.status_code, 404)
        r_trav = self.client.get("/fonts/../config.py", base_url=self.https_url)
        self.assertEqual(r_trav.status_code, 404)
        r_ttf = self.client.get("/fonts/GoogleSans-Regular.ttf", base_url=self.https_url)
        self.assertEqual(r_ttf.status_code, 200)
        r_ttf.close()

    def test_13_server_side_validation_and_payload_limit(self):
        csrf = self._autenticar(self.user_row, "UsuarioForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row):
            r_date = self.client.post(
                "/api/despesas",
                json={
                    "descricao": "Teste",
                    "valor": 100.0,
                    "data_compra": "31/12/2026",
                    "setor_id": 1,
                    "fornecedor_id": 1,
                    "categoria_id": 1,
                },
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_date.status_code, 400)

            r_len = self.client.post(
                "/api/despesas",
                json={
                    "descricao": "A" * 300,
                    "valor": 100.0,
                    "data_compra": "2026-05-01",
                    "setor_id": 1,
                    "fornecedor_id": 1,
                    "categoria_id": 1,
                },
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_len.status_code, 400)

            r_big = self.client.post(
                "/api/despesas",
                data="x" * (600 * 1024),
                content_type="application/json",
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_big.status_code, 413)
            self.assertIn("erro", r_big.get_json())

    def test_14_password_hashing_and_csv_sanitization(self):
        with self.assertRaises(ValueError):
            database._hash_senha("1234567")
        h = database._hash_senha("SenhaForte!2026")
        self.assertTrue(h.startswith("$2b$12$"))
        self.assertTrue(database.verificar_senha("SenhaForte!2026", h))
        self.assertFalse(database.verificar_senha("OutraSenha", h))

        self.assertEqual(app_module._sanitizar_celula_csv("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(app_module._sanitizar_celula_csv("+1+1"), "'+1+1")
        self.assertEqual(app_module._sanitizar_celula_csv("Normal"), "Normal")

    def test_15_clean_error_handlers_without_stack_traces(self):
        r_404_api = self.client.get("/api/rota-inexistente", base_url=self.https_url)
        self.assertEqual(r_404_api.status_code, 404)
        self.assertEqual(r_404_api.get_json(), {"erro": "Recurso não encontrado."})

        r_404_html = self.client.get("/pagina-inexistente", base_url=self.https_url)
        self.assertEqual(r_404_html.status_code, 404)
        self.assertNotIn("Traceback", r_404_html.get_data(as_text=True))

    def test_16_redis_rate_limiting_and_fallback(self):
        class FakeRedis:
            def __init__(self):
                self.counts = {}

            def eval(self, _script, _numkeys, key, _ttl):
                self.counts[key] = self.counts.get(key, 0) + 1
                return self.counts[key]

            def delete(self, key):
                self.counts.pop(key, None)

        fake = FakeRedis()
        with patch.object(app_module, "_obter_redis_client", return_value=fake):
            self.assertTrue(app_module._verificar_rate_limit("k_redis", 2, 60))
            self.assertTrue(app_module._verificar_rate_limit("k_redis", 2, 60))
            self.assertFalse(app_module._verificar_rate_limit("k_redis", 2, 60))
            app_module._limpar_rate_limit("k_redis")
            self.assertTrue(app_module._verificar_rate_limit("k_redis", 2, 60))

        class BrokenRedis:
            def eval(self, *_args, **_kwargs):
                raise ConnectionError("Redis offline")

        with patch.object(app_module, "_obter_redis_client", return_value=BrokenRedis()):
            self.assertTrue(app_module._verificar_rate_limit("k_fallback", 2, 60))
            self.assertTrue(app_module._verificar_rate_limit("k_fallback", 2, 60))
            self.assertFalse(app_module._verificar_rate_limit("k_fallback", 2, 60))

    def test_17_recaptcha_login_and_forgot_password(self):
        class _FakeHTTPResp:
            def __init__(self, payload: bytes):
                self._payload = payload

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        with patch.object(config, "RECAPTCHA_ENABLED", True), \
             patch.object(config, "RECAPTCHA_SITE_KEY", "site_key_teste"), \
             patch.object(config, "RECAPTCHA_SECRET_KEY", "secret_key_teste"), \
             patch.object(config, "RECAPTCHA_VERIFY_HOSTNAME", True), \
             patch.object(database, "preaquecer_pool_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):

            # CSP em /login libera estritamente Google reCAPTCHA sem unsafe-inline
            r_get_login = self.client.get("/login", base_url=self.https_url)
            self.assertEqual(r_get_login.status_code, 200)
            csp_login = r_get_login.headers.get("Content-Security-Policy", "")
            self.assertIn("https://www.google.com/recaptcha/", csp_login)
            self.assertIn("https://www.gstatic.com/recaptcha/", csp_login)
            self.assertNotIn("script-src 'self' 'unsafe-inline'", csp_login)
            self.assertIn('data-sitekey="site_key_teste"', r_get_login.get_data(as_text=True))

            with self.client.session_transaction(base_url=self.https_url) as sess:
                csrf = sess.get("_csrf_token")

            # Sem token reCAPTCHA -> bloqueado com 400
            r_missing = self.client.post(
                "/login",
                data={"username": "admin", "senha": "AdminForte#2026", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_missing.status_code, 400)

            # Hostname divergente -> bloqueado com 400
            bad_host_resp = _FakeHTTPResp(b'{"success": true, "hostname": "phishing.evil.com"}')
            with patch.object(app_module.urllib.request, "urlopen", return_value=bad_host_resp):
                r_bad_host = self.client.post(
                    "/login",
                    data={"username": "admin", "senha": "AdminForte#2026", "_csrf_token": csrf, "g-recaptcha-response": "tok"},
                    base_url=self.https_url,
                )
                self.assertEqual(r_bad_host.status_code, 400)

            # Falha de rede -> fail-closed (400)
            with patch.object(app_module.urllib.request, "urlopen", side_effect=OSError("timeout")):
                r_net_err = self.client.post(
                    "/esqueci-senha",
                    data={"identificador": "admin@empresa.local", "_csrf_token": csrf, "g-recaptcha-response": "tok"},
                    base_url=self.https_url,
                )
                self.assertEqual(r_net_err.status_code, 400)

            # Token válido com hostname correto -> login autorizado
            ok_resp = _FakeHTTPResp(b'{"success": true, "hostname": "app.budgetcontrol.local"}')
            with patch.object(app_module.urllib.request, "urlopen", return_value=ok_resp), \
                 patch.object(database, "buscar_usuario_por_username", return_value=self.admin_row), \
                 patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
                 patch.object(database, "atualizar_ultimo_acesso_async"):
                r_ok = self.client.post(
                    "/login",
                    data={"username": "admin", "senha": "AdminForte#2026", "_csrf_token": csrf, "g-recaptcha-response": "tok_ok"},
                    base_url=self.https_url,
                )
                self.assertEqual(r_ok.status_code, 302)

                # Em rotas autenticadas (/), CSP continua estrita (sem domínios do Google)
                r_dash = self.client.get("/", base_url=self.https_url)
                csp_dash = r_dash.headers.get("Content-Security-Policy", "")
                self.assertIn("script-src 'self';", csp_dash)
                self.assertNotIn("google.com/recaptcha", csp_dash)

    def test_18_otp_password_recovery_flow_supabase(self):
        csrf = self._obter_csrf()
        fake_user = {
            "id": 1,
            "username": "admin",
            "nome_completo": "Administrador",
            "email": "admin@empresa.local",
            "telefone": "",
            "email_confirmado": True,
            "supabase_auth_id": "",
        }
        fake_desafio = {
            "id": 10,
            "challenge_id": "chal_" + "a" * 32,
            "usuario_id": 1,
            "tipo": "reset_senha",
            "email_destino": "admin@empresa.local",
            "otp_dev_hash": None,
            "tentativas": 0,
            "max_tentativas": 5,
            "username": "admin",
            "nome_completo": "Administrador",
            "supabase_auth_id": "",
        }
        fake_reset_token = "reset_" + "b" * 32

        # Etapa 1: solicitar OTP (Supabase Auth mockado)
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "buscar_usuario_ativo_por_identificador", return_value=fake_user), \
             patch.object(app_module, "_supabase_enviar_otp_email", return_value=True) as mock_send, \
             patch.object(database, "criar_desafio_otp", return_value=fake_desafio):
            r_step1 = self.client.post(
                "/esqueci-senha",
                data={"identificador": "admin@empresa.local", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_step1.status_code, 302)
            self.assertIn("/esqueci-senha/verificar", r_step1.headers["Location"])
            mock_send.assert_called_once_with("admin@empresa.local")

        # Cooldown de reenvio ativo (60s) -> retorna 429 com Retry-After
        with patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            r_resend = self.client.post(
                "/esqueci-senha/reenviar",
                data={"_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_resend.status_code, 429)
            self.assertTrue(int(r_resend.headers.get("Retry-After", "0")) > 0)

        # Etapa 2: código errado -> 400 e incrementa falha
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "obter_desafio_otp_ativo", return_value=fake_desafio), \
             patch.object(app_module, "_supabase_verificar_otp_email", return_value=(False, "")), \
             patch.object(database, "registrar_falha_otp", return_value={"tentativas": 1, "restantes": 4, "bloqueado": False}) as mock_fail:
            r_wrong = self.client.post(
                "/esqueci-senha/verificar",
                data={"codigo_otp": "000000", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_wrong.status_code, 400)
            mock_fail.assert_called_once()

        # Etapa 2: código válido -> redireciona para etapa 3 (/esqueci-senha/nova-senha)
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "obter_desafio_otp_ativo", return_value=fake_desafio), \
             patch.object(app_module, "_supabase_verificar_otp_email", return_value=(True, "uuid-sb-1")), \
             patch.object(database, "marcar_desafio_otp_verificado", return_value=fake_reset_token), \
             patch.object(database, "salvar_supabase_auth_id") as mock_save_sb:
            r_ok_otp = self.client.post(
                "/esqueci-senha/verificar",
                data={"codigo_otp": "123456", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_ok_otp.status_code, 302)
            self.assertIn("/esqueci-senha/nova-senha", r_ok_otp.headers["Location"])
            mock_save_sb.assert_called_once_with(1, "uuid-sb-1")

        # Etapa 3: define nova senha -> redireciona para /login?reset=1 e dispara notificação
        with patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "validar_reset_token_otp", return_value={"usuario_id": 1, "username": "admin", "nome_completo": "Administrador", "email": "admin@empresa.local"}), \
             patch.object(database, "consumir_reset_token_otp_e_redefinir_senha", return_value={"usuario_id": 1, "username": "admin", "nome_completo": "Administrador", "email": "admin@empresa.local", "desafio_id": 10}), \
             patch.object(app_module, "_enviar_notificacao_senha_alterada_async") as mock_notif:
            r_step3 = self.client.post(
                "/esqueci-senha/nova-senha",
                data={"nova_senha": "NovaSenhaForte#2026", "confirmar_senha": "NovaSenhaForte#2026", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_step3.status_code, 302)
            self.assertIn("/login?reset=1", r_step3.headers["Location"])
            mock_notif.assert_called_once()

        # Anti-enumeração: conta inexistente segue o mesmo redirect sem revelar inexistência
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
             patch.object(database, "buscar_usuario_ativo_por_identificador", return_value=None), \
             patch.object(database, "verificar_senha_dummy") as mock_dummy:
            r_inex = self.client.post(
                "/esqueci-senha",
                data={"identificador": "naoexiste@empresa.local", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_inex.status_code, 302)
            self.assertIn("/esqueci-senha/verificar", r_inex.headers["Location"])
            mock_dummy.assert_called_once()

    def test_19_confirm_signup_first_login_otp(self):
        csrf = self._obter_csrf()
        novo_user = dict(self.user_row, email_confirmado=False)
        confirmado_user = dict(self.user_row, email_confirmado=True)
        fake_desafio = {
            "id": 22,
            "challenge_id": "conf_" + "c" * 32,
            "usuario_id": 2,
            "tipo": "confirmar_cadastro",
            "email_destino": "analista@empresa.local",
            "otp_dev_hash": None,
            "tentativas": 0,
            "max_tentativas": 5,
            "username": "analista",
            "nome_completo": "Analista Comum",
            "supabase_auth_id": "",
        }

        # Primeiro login com email_confirmado=False redireciona para /confirmar-cadastro sem criar sessão autenticada
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "buscar_usuario_por_username", return_value=novo_user), \
             patch.object(app_module, "_supabase_enviar_otp_email", return_value=True), \
             patch.object(database, "criar_desafio_otp", return_value=fake_desafio):
            r_login = self.client.post(
                "/login",
                data={"username": "analista", "senha": "UsuarioForte#2026", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_login.status_code, 302)
            self.assertIn("/confirmar-cadastro", r_login.headers["Location"])

        # Antes de confirmar OTP, acesso ao dashboard continua bloqueado
        r_blocked = self.client.get("/", base_url=self.https_url)
        self.assertEqual(r_blocked.status_code, 302)
        self.assertIn("/login", r_blocked.headers["Location"])

        # Confirmação do OTP libera a sessão e redireciona ao dashboard
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "obter_desafio_otp_ativo", return_value=fake_desafio), \
             patch.object(app_module, "_supabase_verificar_otp_email", return_value=(True, "uuid-sb-2")), \
             patch.object(database, "marcar_desafio_otp_verificado", return_value=None), \
             patch.object(database, "confirmar_email_usuario", return_value=confirmado_user), \
             patch.object(database, "salvar_supabase_auth_id"), \
             patch.object(database, "atualizar_ultimo_acesso_async"):
            r_conf = self.client.post(
                "/confirmar-cadastro",
                data={"codigo_otp": "654321", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_conf.status_code, 302)
            self.assertEqual(r_conf.headers["Location"], "/")

    def test_20_minha_conta_email_otp_and_phone_update(self):
        csrf = self._autenticar(self.user_row, "UsuarioForte#2026")
        fake_desafio = {
            "id": 33,
            "challenge_id": "mail_" + "d" * 32,
            "usuario_id": 2,
            "tipo": "troca_email",
            "email_destino": "novo.analista@empresa.local",
            "otp_dev_hash": None,
            "tentativas": 0,
            "max_tentativas": 5,
            "username": "analista",
            "nome_completo": "Analista Comum",
            "supabase_auth_id": "",
        }

        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row), \
             patch.object(database, "buscar_usuario_por_username", return_value=self.user_row):
            # Senha atual incorreta bloqueia troca de telefone (403)
            r_bad_pw = self.client.put(
                "/api/minha-conta/telefone",
                json={"telefone": "(11) 98888-7777", "senha_atual": "Errada#2026"},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_bad_pw.status_code, 403)

            # Alteração de telefone válida normaliza e dispara notificação de segurança
            with patch.object(
                database,
                "atualizar_telefone_usuario",
                return_value={
                    "id": 2,
                    "username": "analista",
                    "nome_completo": "Analista Comum",
                    "email": "analista@empresa.local",
                    "telefone_anterior": "",
                    "telefone_novo": "+5511988887777",
                    "supabase_auth_id": "",
                },
            ), patch.object(app_module, "_enviar_notificacao_telefone_alterado_async") as mock_tel_notif:
                r_tel_ok = self.client.put(
                    "/api/minha-conta/telefone",
                    json={"telefone": "(11) 98888-7777", "senha_atual": "UsuarioForte#2026"},
                    headers={"X-CSRF-Token": csrf},
                    base_url=self.https_url,
                )
                self.assertEqual(r_tel_ok.status_code, 200)
                self.assertEqual(r_tel_ok.get_json()["telefone"], "+5511988887777")
                mock_tel_notif.assert_called_once()

            # Solicitar troca de e-mail envia OTP e confirma com código 6 dígitos
            with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
                 patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
                 patch.object(database, "verificar_email_disponivel_para_usuario", return_value="novo.analista@empresa.local"), \
                 patch.object(app_module, "_supabase_enviar_otp_email", return_value=True), \
                 patch.object(database, "criar_desafio_otp", return_value=fake_desafio):
                r_req_mail = self.client.post(
                    "/api/minha-conta/email/solicitar",
                    json={"novo_email": "novo.analista@empresa.local", "senha_atual": "UsuarioForte#2026"},
                    headers={"X-CSRF-Token": csrf},
                    base_url=self.https_url,
                )
                self.assertEqual(r_req_mail.status_code, 200)

            with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
                 patch.object(config, "SUPABASE_ANON_KEY", "anon_key"), \
                 patch.object(database, "obter_desafio_otp_ativo", return_value=fake_desafio), \
                 patch.object(app_module, "_supabase_verificar_otp_email", return_value=(True, "uuid-sb-2")), \
                 patch.object(database, "marcar_desafio_otp_verificado", return_value=None), \
                 patch.object(
                     database,
                     "atualizar_email_usuario_confirmado",
                     return_value={
                         "id": 2,
                         "username": "analista",
                         "nome_completo": "Analista Comum",
                         "email_anterior": "analista@empresa.local",
                         "email_novo": "novo.analista@empresa.local",
                         "supabase_auth_id": "uuid-sb-2",
                     },
                 ), \
                 patch.object(database, "salvar_supabase_auth_id"), \
                 patch.object(app_module, "_supabase_atualizar_usuario_auth", return_value=True):
                r_conf_mail = self.client.post(
                    "/api/minha-conta/email/confirmar",
                    json={"codigo_otp": "998877"},
                    headers={"X-CSRF-Token": csrf},
                    base_url=self.https_url,
                )
                self.assertEqual(r_conf_mail.status_code, 200)
                self.assertEqual(r_conf_mail.get_json()["email"], "novo.analista@empresa.local")

        # Validação unitária de normalização de telefone BR/E.164
        self.assertEqual(database._validar_telefone("(11) 98888-7777"), "+5511988887777")
        self.assertEqual(database._validar_telefone("+5511988887777"), "+5511988887777")
        with self.assertRaises(ValueError):
            database._validar_telefone("123")

    def test_21_rate_limit_pg_fallback_headers_and_progressive_lockout(self):
        # 1. Fallback persistente em PostgreSQL quando Redis está ausente
        pg_result = {
            "permitido": False,
            "contagem": 4,
            "limite": 3,
            "restante": 0,
            "retry_after": 42,
            "reset_epoch": 1900000000,
        }
        with patch.object(config, "RATE_LIMIT_PG_FALLBACK", True), \
             patch.object(app_module, "_obter_redis_client", return_value=None), \
             patch.object(database, "consumir_rate_limit_pg", return_value=pg_result) as mock_pg:
            res = app_module._avaliar_rate_limit("pg_test", 3, 60, persistente=True)
            self.assertFalse(res["permitido"])
            self.assertEqual(res["retry_after"], 42)
            mock_pg.assert_called_once_with("pg_test", 3, 60)

        # 2. Bloqueio progressivo após 6 falhas de login + headers Retry-After e X-RateLimit-*
        csrf = self._obter_csrf()
        with patch.object(database, "buscar_usuario_por_username", return_value=None), \
             patch.object(database, "verificar_senha_dummy"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            for _ in range(6):
                r_fail = self.client.post(
                    "/login",
                    data={"username": "alvo_lockout", "senha": "errada", "_csrf_token": csrf},
                    base_url=self.https_url,
                )
                self.assertEqual(r_fail.status_code, 200)
            r_locked = self.client.post(
                "/login",
                data={"username": "alvo_lockout", "senha": "errada", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_locked.status_code, 429)
            self.assertTrue(int(r_locked.headers.get("Retry-After", "0")) >= 100)
            self.assertIn("X-RateLimit-Limit", r_locked.headers)
            self.assertEqual(r_locked.headers.get("X-RateLimit-Remaining"), "0")

        # 3. Rate limit em rota administrativa sensível (DELETE /api/despesas/limpar-todas)
        app_module._rate_limit_buckets.clear()
        app_module._lockout_mem_buckets.clear()
        csrf_admin = self._autenticar(self.admin_row, "AdminForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "limpar_todas_despesas", return_value=0):
            statuses = []
            last_resp = None
            for _ in range(4):
                last_resp = self.client.delete(
                    "/api/despesas/limpar-todas",
                    headers={"X-CSRF-Token": csrf_admin},
                    base_url=self.https_url,
                )
                statuses.append(last_resp.status_code)
            self.assertEqual(statuses, [200, 200, 200, 429])
            self.assertTrue(int(last_resp.headers.get("Retry-After", "0")) > 0)

    def test_22_password_complexity_validation(self):
        """Testes de validação de complexidade de senha (10+ chars, números, especiais)."""
        import password_validation

        # 1. Senha muito curta (< 10 chars) -> inválida
        resultado_curta = password_validation.validar_senha_complexidade("Abc@123")
        self.assertFalse(resultado_curta["valida"])
        self.assertTrue(any("10 caracteres" in e for e in resultado_curta["erros"]))

        # 2. Senha sem números -> inválida
        resultado_sem_num = password_validation.validar_senha_complexidade("SenhaAbcDef@")
        self.assertFalse(resultado_sem_num["valida"])
        self.assertTrue(any("número" in e for e in resultado_sem_num["erros"]))

        # 3. Senha sem caracteres especiais -> inválida
        resultado_sem_esp = password_validation.validar_senha_complexidade("SenhaAbcDef123")
        self.assertFalse(resultado_sem_esp["valida"])
        self.assertTrue(any("especial" in e for e in resultado_sem_esp["erros"]))

        # 4. Senha válida com 10 chars, número e especial -> válida
        resultado_ok = password_validation.validar_senha_complexidade("Abc@123def")
        self.assertTrue(resultado_ok["valida"])
        self.assertEqual(len(resultado_ok["erros"]), 0)
        self.assertGreater(resultado_ok["forca"], 0)
        self.assertLessEqual(resultado_ok["forca"], 100)

        # 5. Senha forte com 15+ chars, múltiplas complexidades -> forca alta
        resultado_forte = password_validation.validar_senha_complexidade("SenhaSegura@123MuitoFort")
        self.assertTrue(resultado_forte["valida"])
        self.assertGreater(resultado_forte["forca"], 70)

        # 6. Senha com username integrado -> inválida com wrapper retrocompatível
        valida, msg = password_validation.validar_senha_segura("admin@123abc", username="admin")
        self.assertFalse(valida)
        self.assertIn("nome de usuário", msg.lower())

    def test_23_password_validation_endpoints(self):
        """Testa o contrato POST protegido de validação e troca de senha."""
        csrf_publico = self._obter_csrf()
        r_get = self.client.get(
            "/api/validar-senha?senha=Senha@123Forte",
            base_url=self.https_url,
        )
        self.assertEqual(r_get.status_code, 405)
        r_sem_csrf = self.client.post(
            "/api/validar-senha",
            json={"senha": "Senha@123Forte"},
            base_url=self.https_url,
        )
        self.assertEqual(r_sem_csrf.status_code, 403)
        r_tipo_invalido = self.client.post(
            "/api/validar-senha",
            json={"senha": ["Senha@123Forte"]},
            headers={"X-CSRF-Token": csrf_publico},
            base_url=self.https_url,
        )
        self.assertEqual(r_tipo_invalido.status_code, 400)

        # 1. POST com senha fraca retorna feedback sem colocar o valor na URL
        r_fraca = self.client.post(
            "/api/validar-senha",
            json={"senha": "Fracooo"},
            headers={"X-CSRF-Token": csrf_publico},
            base_url=self.https_url,
        )
        self.assertEqual(r_fraca.status_code, 200)
        data = r_fraca.get_json()
        self.assertFalse(data["valida"])
        self.assertGreater(len(data["erros"]), 0)
        self.assertGreater(len(data["sugestoes"]), 0)

        # 2. POST com senha válida retorna valida=true
        r_ok = self.client.post(
            "/api/validar-senha",
            json={"senha": "Senha@123Forte"},
            headers={"X-CSRF-Token": csrf_publico},
            base_url=self.https_url,
        )
        self.assertEqual(r_ok.status_code, 200)
        data_ok = r_ok.get_json()
        self.assertTrue(data_ok["valida"])
        self.assertEqual(len(data_ok["erros"]), 0)
        self.assertGreaterEqual(data_ok["forca"], 50)

        # 3. POST /api/trocar-senha com senha fraca -> retorna erro 400
        csrf = self._autenticar(self.user_row, "UsuarioForte#2026")
        with patch.object(database, "buscar_usuario_por_username", return_value=self.user_row), \
             patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row):
            r_fraca_change = self.client.post(
                "/api/trocar-senha",
                json={"senha_atual": "UsuarioForte#2026", "nova_senha": "Curta", "confirmar": "Curta"},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_fraca_change.status_code, 400)
            data_change = r_fraca_change.get_json()
            self.assertIn("erro", data_change)
            self.assertIn("sugestoes", data_change)

        # 4. POST /api/trocar-senha com senha válida e confirmar correto -> sucesso
        with patch.object(database, "buscar_usuario_por_username", return_value=self.user_row), \
             patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.user_row), \
             patch.object(database, "trocar_senha"), \
             patch.object(app_module, "_enviar_notificacao_senha_alterada_async"):
            r_ok_change = self.client.post(
                "/api/trocar-senha",
                json={"senha_atual": "UsuarioForte#2026", "nova_senha": "NovaSenha@123", "confirmar": "NovaSenha@123"},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_ok_change.status_code, 200)
            data_ok_change = r_ok_change.get_json()
            self.assertTrue(data_ok_change.get("sucesso", False))

    def test_23b_json_contract_rejects_non_objects_and_coerced_security_flags(self):
        csrf = self._autenticar(self.admin_row, "AdminForte#2026")
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "atualizar_usuario") as atualizar_usuario, \
             patch.object(database, "atualizar_setor") as atualizar_setor:
            resposta_array = self.client.put(
                "/api/usuarios/2",
                json=[{"ativo": True}],
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            resposta_ativo_texto = self.client.put(
                "/api/usuarios/2",
                json={"nome_completo": "Usuário", "tipo": "usuario", "ativo": "false"},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            resposta_campo_desconhecido = self.client.put(
                "/api/usuarios/2",
                json={"nome_completo": "Usuário", "tipo": "usuario", "ativo": True, "tipo_admin": True},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )
            resposta_setor_texto = self.client.put(
                "/api/setores/1",
                json={"nome": "TI", "descricao": "", "realiza_compras": "false"},
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )

        self.assertEqual(resposta_array.status_code, 400)
        self.assertEqual(resposta_ativo_texto.status_code, 400)
        self.assertEqual(resposta_campo_desconhecido.status_code, 400)
        self.assertEqual(resposta_setor_texto.status_code, 400)
        atualizar_usuario.assert_not_called()
        atualizar_setor.assert_not_called()
        self.assertFalse(database.normalizar_permissoes({"despesas_excluir": "false"})["despesas_excluir"])
        with self.assertRaisesRegex(ValueError, "Cada permissão"):
            database.validar_permissoes_entrada({"despesas_excluir": "false"})
        with self.assertRaisesRegex(ValueError, "desconhecidas"):
            database.validar_permissoes_entrada({"admin": True})

    def test_23c_expense_schema_accepts_frontend_select_ids_as_numeric_strings(self):
        csrf = self._autenticar(self.admin_row, "AdminForte#2026")
        payload = {
            "descricao": "Despesa de teste",
            "valor": 10.5,
            "data_compra": "2026-12-20",
            "setor_id": "1",
            "setor_destino_id": "2",
            "fornecedor_id": "3",
            "categoria_id": "4",
            "destino": "Escritório",
        }
        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "cadastrar_despesa", return_value={"id": 99}) as cadastrar:
            resposta = self.client.post(
                "/api/despesas",
                json=payload,
                headers={"X-CSRF-Token": csrf},
                base_url=self.https_url,
            )

        self.assertEqual(resposta.status_code, 201)
        self.assertEqual(cadastrar.call_args.kwargs["setor_id"], 1)
        self.assertEqual(cadastrar.call_args.kwargs["setor_destino_id"], 2)

    def test_25_runtime_schema_guards_are_read_only(self):
        with patch.object(database, "_schema_setor_destino_ok", False), \
             patch.object(database, "_schema_permissoes_ok", False), \
             patch.object(database, "_schema_config_empresa_ok", False), \
             patch.object(database, "_verificar_schema_em_leitura") as verificar:
            database._garantir_coluna_setor_destino()
            database._garantir_coluna_permissoes()
            database._garantir_tabela_config_empresa()

        self.assertEqual(verificar.call_count, 3)
        for chamadas in verificar.call_args_list:
            consultas = chamadas.args[0]
            self.assertTrue(consultas)
            self.assertTrue(all(consulta.lstrip().upper().startswith("SELECT ") for consulta in consultas))
            self.assertFalse(any("CREATE " in consulta.upper() or "ALTER " in consulta.upper() for consulta in consultas))

    def test_26_runtime_migration_separates_application_role_without_destructive_sql(self):
        migration = (REPO_DIR / "DB scripts" / "migration_runtime_least_privilege.sql").read_text(encoding="utf-8")
        migration_upper = migration.upper()
        self.assertIn("CREATE ROLE BUDGETCONTROL_APP", migration_upper)
        self.assertIn("NOBYPASSRLS", migration_upper)
        self.assertIn("NOLOGIN", migration_upper)
        self.assertIn("GRANT USAGE, SELECT, UPDATE ON SEQUENCE", migration_upper)
        self.assertIn("TO BUDGETCONTROL_APP", migration_upper)
        self.assertNotRegex(migration_upper, r"\bDROP\s+(TABLE|COLUMN|POLICY|ROLE)\b")
        self.assertNotRegex(migration_upper, r"\bTRUNCATE\b")

    def test_24_password_hash_with_validation(self):
        """Teste que _hash_senha agora valida complexidade."""
        # 1. Senha < 10 chars -> ValueError
        with self.assertRaises(ValueError):
            database._hash_senha("Abc@12")

        # 2. Senha sem número -> ValueError
        with self.assertRaises(ValueError):
            database._hash_senha("SenhaAbcDef@")

        # 3. Senha sem especial -> ValueError
        with self.assertRaises(ValueError):
            database._hash_senha("SenhaAbcDef123")

        # 4. Senha válida -> retorna hash bcrypt válido
        h = database._hash_senha("SenhaValida@123")
        self.assertTrue(h.startswith("$2b$12$"))
        self.assertTrue(database.verificar_senha("SenhaValida@123", h))

    def test_27_supabase_auth_headers_and_otp_retry(self):
        class _FakeHTTPResp:
            def __init__(self, status: int, payload: bytes):
                self.status = status
                self._payload = payload

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        # 1. sb_secret_... envia somente header apikey (sem Authorization: Bearer)
        captured_headers = []

        def fake_urlopen_secret(req, **_kwargs):
            captured_headers.append(dict(req.header_items()))
            return _FakeHTTPResp(200, b'{"id": "uuid-1"}')

        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_abc123"), \
             patch.object(app_module.urllib.request, "urlopen", side_effect=fake_urlopen_secret):
            status, _ = app_module._supabase_http_request("POST", "/auth/v1/admin/users", {"email": "a@b.com"}, usar_service_role=True)
        self.assertEqual(status, 200)
        hdrs_lower = {k.lower(): v for k, v in captured_headers[-1].items()}
        self.assertEqual(hdrs_lower.get("apikey"), "sb_secret_abc123")
        self.assertNotIn("authorization", hdrs_lower)

        # 2. JWT legado (eyJ...) envia apikey e Authorization: Bearer
        legacy_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.sig"
        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", legacy_jwt), \
             patch.object(app_module.urllib.request, "urlopen", side_effect=fake_urlopen_secret):
            status, _ = app_module._supabase_http_request("POST", "/auth/v1/admin/users", {"email": "a@b.com"}, usar_service_role=True)
        self.assertEqual(status, 200)
        hdrs_lower = {k.lower(): v for k, v in captured_headers[-1].items()}
        self.assertEqual(hdrs_lower.get("apikey"), legacy_jwt)
        self.assertEqual(hdrs_lower.get("authorization"), f"Bearer {legacy_jwt}")

        # 3. Falha no /auth/v1/admin/users (401/403) faz /auth/v1/otp usar create_user=True
        chamadas_http = []

        def fake_admin_fail(_metodo, caminho, payload=None, usar_service_role=False):
            chamadas_http.append((caminho, payload, usar_service_role))
            if caminho == "/auth/v1/admin/users":
                return 403, {"error_code": "bad_jwt", "message": "unrecognized JWT kid"}
            return 200, {}

        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "sb_publishable_123"), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_123"), \
             patch.object(app_module, "_supabase_http_request", side_effect=fake_admin_fail):
            self.assertTrue(app_module._supabase_enviar_otp_email("u@empresa.local"))
        self.assertEqual(chamadas_http[1][0], "/auth/v1/otp")
        self.assertTrue(chamadas_http[1][1]["create_user"])

        # 4. Se admin retornar garantido mas /otp retornar 422 otp_disabled, faz retry com create_user=True
        chamadas_retry = []

        def fake_otp_disabled(_metodo, caminho, payload=None, usar_service_role=False):
            chamadas_retry.append((caminho, payload))
            if caminho == "/auth/v1/admin/users":
                return 422, {"error_code": "email_exists", "msg": "A user with this email address has already been registered"}
            if caminho == "/auth/v1/otp" and payload.get("create_user") is False:
                return 422, {"error_code": "otp_disabled", "msg": "Signups not allowed for otp"}
            return 200, {}

        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "sb_publishable_123"), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_123"), \
             patch.object(app_module, "_supabase_http_request", side_effect=fake_otp_disabled):
            self.assertTrue(app_module._supabase_enviar_otp_email("u@empresa.local"))
        self.assertEqual([c[1].get("create_user") for c in chamadas_retry if c[0] == "/auth/v1/otp"], [False, True])

        # 5. _supabase_verificar_otp_email tenta type='signup' mesmo com SERVICE_ROLE_KEY configurada
        tipos_verificados = []

        def fake_verify(_metodo, _caminho, payload=None, usar_service_role=False):
            tipos_verificados.append(payload.get("type"))
            if payload.get("type") == "email":
                return 403, {"error_code": "otp_expired", "msg": "Token has expired or is invalid"}
            return 200, {"user": {"id": "uuid-signup-1"}}

        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "sb_publishable_123"), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_123"), \
             patch.object(app_module, "_supabase_http_request", side_effect=fake_verify):
            ok, auth_id = app_module._supabase_verificar_otp_email("u@empresa.local", "123456")
        self.assertTrue(ok)
        self.assertEqual(auth_id, "uuid-signup-1")
        self.assertEqual(tipos_verificados, ["email", "signup"])

    def test_28_otp_smtp_direct_and_supabase_fallback(self):
        import re as _re

        csrf = self._obter_csrf()
        fake_user = {
            "id": 1,
            "username": "admin",
            "nome_completo": "Administrador",
            "email": "admin@empresa.local",
            "telefone": "",
            "email_confirmado": True,
            "supabase_auth_id": "",
        }

        # 1. Fallback automático Supabase -> SMTP no modo OTP_PROVIDER='auto'
        capturado = {"codigo": None, "desafio": None}

        def fake_send_smtp(_dest, _assunto, corpo_texto, _corpo_html):
            m = _re.search(r"\b(\d{6})\b", corpo_texto)
            self.assertIsNotNone(m)
            capturado["codigo"] = m.group(1)
            return True

        def fake_criar_desafio(**kwargs):
            cid = "smtp_" + "s" * 32
            h = database.gerar_hash_otp_dev(cid, kwargs["otp_dev_codigo"]) if kwargs.get("otp_dev_codigo") else None
            capturado["desafio"] = {
                "id": 55,
                "challenge_id": cid,
                "usuario_id": kwargs["usuario_id"],
                "tipo": kwargs["tipo"],
                "email_destino": kwargs["email_destino"],
                "otp_dev_hash": h,
                "tentativas": 0,
                "max_tentativas": kwargs["max_tentativas"],
                "username": "admin",
                "nome_completo": "Administrador",
                "supabase_auth_id": "",
            }
            return capturado["desafio"]

        with patch.object(config, "OTP_PROVIDER", "auto"), \
             patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_ANON_KEY", "sb_publishable_123"), \
             patch.object(config, "SMTP_HOST", "smtp.empresa.local"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "buscar_usuario_ativo_por_identificador", return_value=fake_user), \
             patch.object(app_module, "_supabase_enviar_otp_email", return_value=False) as mock_sb_send, \
             patch.object(app_module, "_enviar_email_smtp_html", side_effect=fake_send_smtp) as mock_smtp, \
             patch.object(database, "criar_desafio_otp", side_effect=fake_criar_desafio):
            r_step1 = self.client.post(
                "/esqueci-senha",
                data={"identificador": "admin@empresa.local", "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_step1.status_code, 302)
            self.assertIn("/esqueci-senha/verificar", r_step1.headers["Location"])
            mock_sb_send.assert_called_once()
            mock_smtp.assert_called_once()
            self.assertIsNotNone(capturado["desafio"]["otp_dev_hash"])

        codigo_errado = "000000" if capturado["codigo"] != "000000" else "999999"
        with patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "obter_desafio_otp_ativo", return_value=capturado["desafio"]), \
             patch.object(app_module, "_supabase_verificar_otp_email") as mock_sb_ver, \
             patch.object(database, "registrar_falha_otp", return_value={"tentativas": 1, "restantes": 4, "bloqueado": False}):
            r_err = self.client.post(
                "/esqueci-senha/verificar",
                data={"codigo_otp": codigo_errado, "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_err.status_code, 400)
            mock_sb_ver.assert_not_called()

        with patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "obter_desafio_otp_ativo", return_value=capturado["desafio"]), \
             patch.object(app_module, "_supabase_verificar_otp_email") as mock_sb_ver, \
             patch.object(database, "marcar_desafio_otp_verificado", return_value="reset_" + "r" * 32):
            r_ok = self.client.post(
                "/esqueci-senha/verificar",
                data={"codigo_otp": capturado["codigo"], "_csrf_token": csrf},
                base_url=self.https_url,
            )
            self.assertEqual(r_ok.status_code, 302)
            self.assertIn("/esqueci-senha/nova-senha", r_ok.headers["Location"])
            mock_sb_ver.assert_not_called()

        # 2. Modo SMTP direto (sem Supabase) em /esqueci-senha e /api/usuarios/<id>/enviar-otp-reset (sem aviso Modo Dev)
        app_module._rate_limit_buckets.clear()
        csrf_admin = self._autenticar(self.admin_row, "AdminForte#2026")
        with patch.object(config, "OTP_PROVIDER", "smtp"), \
             patch.object(config, "SUPABASE_URL", ""), \
             patch.object(config, "SUPABASE_ANON_KEY", ""), \
             patch.object(config, "SMTP_HOST", "smtp.empresa.local"), \
             patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(app_module, "_enviar_email_smtp_html", return_value=True) as mock_smtp_admin, \
             patch.object(database, "criar_desafio_otp", side_effect=fake_criar_desafio):
            r_adm = self.client.post(
                "/api/usuarios/1/enviar-otp-reset",
                headers={"X-CSRF-Token": csrf_admin},
                base_url=self.https_url,
            )
            self.assertEqual(r_adm.status_code, 200)
            msg = r_adm.get_json()["mensagem"]
            self.assertNotIn("Modo Dev", msg)
            mock_smtp_admin.assert_called_once()

    def test_29_forgot_password_returns_503_when_no_otp_provider_configured(self):
        csrf = self._obter_csrf()
        with patch.object(config, "FLASK_DEBUG", False), \
             patch.object(config, "OTP_PROVIDER", "auto"), \
             patch.object(config, "SUPABASE_URL", ""), \
             patch.object(config, "SUPABASE_ANON_KEY", ""), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", ""), \
             patch.object(config, "SMTP_HOST", ""), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)), \
             patch.object(database, "buscar_usuario_ativo_por_identificador") as mock_lookup:
            resp = self.client.post(
                "/esqueci-senha",
                data={"identificador": "qualquer@empresa.local", "_csrf_token": csrf},
                base_url=self.https_url,
            )
        self.assertEqual(resp.status_code, 503)
        mock_lookup.assert_not_called()

    def test_30_login_by_email_and_password_persistence_guards(self):
        # 1. buscar_usuario_por_username aceita e-mail e username (case-insensitive)
        captured_sql = []

        class FakeLoginCursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def execute(self, sql, params):
                captured_sql.append((sql, params))

            def fetchone(self):
                return (
                    1, "admin", self.senha_hash, "Administrador", "admin", True,
                    {}, "admin@empresa.local", 2, "", True, "uuid-sb-admin",
                )

        class FakeLoginConn:
            def __init__(self, senha_hash):
                self.autocommit = True
                self.cur = FakeLoginCursor()
                self.cur.senha_hash = senha_hash
                self.commits = 0
                self.rollbacks = 0

            def cursor(self):
                return self.cur

            def commit(self):
                self.commits += 1

            def rollback(self):
                self.rollbacks += 1

        login_conn = FakeLoginConn(self.admin_hash)

        @contextmanager
        def fake_login_db():
            yield login_conn

        with patch.object(database, "get_db_connection", fake_login_db), \
             patch.object(database, "_garantir_coluna_permissoes"):
            u = database.buscar_usuario_por_username("admin@empresa.local")
        self.assertIsNotNone(u)
        self.assertEqual(u["username"], "admin")
        self.assertEqual(u["email"], "admin@empresa.local")
        self.assertIn("LOWER(email) = LOWER(%s)", captured_sql[0][0])
        self.assertEqual(captured_sql[0][1], ("admin@empresa.local", "admin@empresa.local", "admin@empresa.local"))

        # 2. consumir_reset_token_otp_e_redefinir_senha faz rollback se UPDATE usuarios afetar 0 linhas
        class FakeZeroUpdateCursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def execute(self, sql, _params=None):
                self.row = None
                if "SELECT v.id, u.id" in sql:
                    self.row = (9, 1, "admin", "Administrador", "admin@empresa.local", "")
                elif "UPDATE usuarios" in sql:
                    self.row = None

            def fetchone(self):
                return self.row

        class FakeZeroUpdateConn:
            def __init__(self):
                self.autocommit = True
                self.commits = 0
                self.rollbacks = 0

            def cursor(self):
                return FakeZeroUpdateCursor()

            def commit(self):
                self.commits += 1

            def rollback(self):
                self.rollbacks += 1

        zero_conn_otp = FakeZeroUpdateConn()

        @contextmanager
        def fake_zero_otp_db():
            yield zero_conn_otp

        with patch.object(database, "get_db_connection", fake_zero_otp_db), \
             patch.object(database, "_garantir_coluna_permissoes"), \
             patch.object(database, "_hash_senha", return_value="hash-teste"):
            with self.assertRaisesRegex(RuntimeError, "0 linhas atualizadas"):
                database.consumir_reset_token_otp_e_redefinir_senha("token-valido-123456", "NovaSenha#2026")
        self.assertEqual(zero_conn_otp.commits, 0)
        self.assertEqual(zero_conn_otp.rollbacks, 1)

        # 3. trocar_senha também faz rollback se UPDATE usuarios afetar 0 linhas
        zero_conn_trocar = FakeZeroUpdateConn()

        @contextmanager
        def fake_zero_trocar_db():
            yield zero_conn_trocar

        with patch.object(database, "get_db_connection", fake_zero_trocar_db), \
             patch.object(database, "_garantir_coluna_permissoes"), \
             patch.object(database, "_hash_senha", return_value="hash-teste"):
            with self.assertRaisesRegex(RuntimeError, "0 linhas atualizadas"):
                database.trocar_senha(1, "NovaSenha#2026")
        self.assertEqual(zero_conn_trocar.commits, 0)
        self.assertEqual(zero_conn_trocar.rollbacks, 1)

        # 4. PUT /api/usuarios/1/senha: rejeita senha de 8 chars fraca, aceita forte, mantém sessão do próprio admin e sincroniza Supabase Auth
        csrf_admin = self._autenticar(self.admin_row, "AdminForte#2026")
        admin_atualizado = dict(self.admin_row, session_version=2, supabase_auth_id="uuid-sb-admin")

        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row):
            r_fraca = self.client.put(
                "/api/usuarios/1/senha",
                json={"nova_senha": "abcd1234", "confirmar": "abcd1234"},
                headers={"X-CSRF-Token": csrf_admin},
                base_url=self.https_url,
            )
            self.assertEqual(r_fraca.status_code, 400)
            self.assertIn("sugestoes", r_fraca.get_json())

        def fake_lookup_por_id(_uid):
            return admin_atualizado if fake_lookup_por_id.apos_update else self.admin_row

        fake_lookup_por_id.apos_update = False

        def fake_redefinir(uid, _nova):
            self.assertEqual(uid, 1)
            fake_lookup_por_id.apos_update = True
            return {
                "id": 1,
                "username": "admin",
                "tipo": "admin",
                "email": "admin@empresa.local",
                "nome_completo": "Administrador",
                "supabase_auth_id": "uuid-sb-admin",
                "session_version": 2,
            }

        with patch.object(config, "SUPABASE_URL", "https://proj.supabase.co"), \
             patch.object(config, "SUPABASE_SERVICE_ROLE_KEY", "sb_secret_123"), \
             patch.object(database, "buscar_usuario_por_username_por_id", side_effect=fake_lookup_por_id), \
             patch.object(database, "redefinir_senha_usuario_por_id", side_effect=fake_redefinir), \
             patch.object(app_module, "_supabase_atualizar_usuario_auth", return_value=True) as mock_sb_sync, \
             patch.object(app_module, "_enviar_notificacao_senha_alterada_async"):
            r_ok = self.client.put(
                "/api/usuarios/1/senha",
                json={"nova_senha": "NovaSenhaForte#2026", "confirmar": "NovaSenhaForte#2026"},
                headers={"X-CSRF-Token": csrf_admin},
                base_url=self.https_url,
            )
        self.assertEqual(r_ok.status_code, 200)
        mock_sb_sync.assert_called_once_with("uuid-sb-admin", password="NovaSenhaForte#2026")
        with self.client.session_transaction(base_url=self.https_url) as sess:
            self.assertEqual(sess.get("_user_id"), "1:2")

    def test_42_atualizar_usuario_nao_revoga_sessao_sem_mudanca_permissao(self):
        """Editar nome/e-mail de admin (ou usuário sem alterar permissões) não deve incrementar session_version."""
        def _executar_atualizacao(user_atual_row, *, user_id, nome, tipo, ativo, current_user_id, permissoes, email):
            estado_sql = {"revogar_sessoes": None}

            class FakeCursor:
                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return None

                def execute(self, sql, params=None):
                    self.row = None
                    if "SELECT tipo, ativo, COALESCE(permissoes" in sql:
                        self.row = user_atual_row
                    elif "SELECT 1 FROM usuarios WHERE LOWER(email)" in sql:
                        self.row = None
                    elif "UPDATE usuarios" in sql:
                        estado_sql["revogar_sessoes"] = params[5]
                        self.row = (
                            user_id,
                            "admin" if user_id == 1 else "usuario",
                            params[0],
                            params[2],
                            params[3],
                            params[4],
                            params[1] or "",
                        )

                def fetchone(self):
                    return self.row

            class FakeConn:
                def cursor(self):
                    return FakeCursor()

                def commit(self):
                    pass

            @contextmanager
            def fake_db():
                yield FakeConn()

            with patch.object(database, "get_db_connection", fake_db), \
                 patch.object(database, "_garantir_coluna_permissoes"), \
                 patch.object(database, "invalidar_cache_usuario"):
                atualizado = database.atualizar_usuario(
                    user_id,
                    nome,
                    tipo,
                    ativo,
                    current_user_id,
                    permissoes=permissoes,
                    email=email,
                )
            return atualizado, estado_sql["revogar_sessoes"]

        # 1. Admin editando o próprio nome com permissoes enviadas pelo modal -> NÃO revoga sessão
        perms_admin = {k: True for k in database.PERMISSOES_PADRAO_USUARIO}
        atualizado_admin, revogou_admin = _executar_atualizacao(
            ("admin", True, {}, "admin@empresa.local"),
            user_id=1,
            nome="Administrador Novo",
            tipo="admin",
            ativo=True,
            current_user_id=1,
            permissoes=perms_admin,
            email="admin@empresa.local",
        )
        self.assertEqual(atualizado_admin["nome_completo"], "Administrador Novo")
        self.assertFalse(revogou_admin)

        # 2. Usuário padrão editando apenas nome (permissões idênticas) -> NÃO revoga sessão
        perms_padrao = database.normalizar_permissoes({}, "usuario")
        _, revogou_user_igual = _executar_atualizacao(
            ("usuario", True, perms_padrao, "user@empresa.local"),
            user_id=2,
            nome="Usuário Renomeado",
            tipo="usuario",
            ativo=True,
            current_user_id=1,
            permissoes=dict(perms_padrao),
            email="user@empresa.local",
        )
        self.assertFalse(revogou_user_igual)

        # 3. Usuário padrão com permissão efetivamente alterada -> REVOGA sessão
        perms_alteradas = dict(perms_padrao)
        primeira_chave = next(iter(perms_alteradas))
        perms_alteradas[primeira_chave] = not perms_alteradas[primeira_chave]
        _, revogou_user_diff = _executar_atualizacao(
            ("usuario", True, perms_padrao, "user@empresa.local"),
            user_id=2,
            nome="Usuário Renomeado",
            tipo="usuario",
            ativo=True,
            current_user_id=1,
            permissoes=perms_alteradas,
            email="user@empresa.local",
        )
        self.assertTrue(revogou_user_diff)


if __name__ == "__main__":
    unittest.main(verbosity=2)
