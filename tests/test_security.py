"""
Suíte automatizada de testes de segurança — BudgetControl SaaS.

Executa verificações defensivas usando o Flask Test Client com mocks de banco,
cobrindo HTTPS, cabeçalhos HTTP, cookies, autenticação, CSRF, CORS, RBAC,
rate limiting, Open Redirect, XSS, validação de upload (magic bytes),
whitelist de /fonts, validação server-side, limites de payload, hash bcrypt
e sanitização contra CSV Formula Injection.
"""
import base64
import os
import sys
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

REPO_DIR = Path(__file__).resolve().parent.parent
APP_DIR = REPO_DIR / "python sections"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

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
        self.client = app_module.app.test_client()
        self.https_url = "https://app.budgetcontrol.local"
        self.http_url = "http://app.budgetcontrol.local"

        self.admin_row = {
            "id": 1,
            "username": "admin",
            "nome_completo": "Administrador",
            "email": "admin@empresa.local",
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
