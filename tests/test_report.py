"""
Suíte automatizada de testes para o motor de PDFs (report.py),
identidade da empresa nos relatórios e filtros ativos.
"""
import base64
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image as PILImage
from PIL import ImageDraw

os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "budget_test")
os.environ.setdefault("DB_USER", "postgres")
os.environ.setdefault("DB_PASSWORD", "test_only_not_real_secret_12345")
os.environ.setdefault("SECRET_KEY", "b" * 64)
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
import report  # noqa: E402


def _gerar_data_url(largura: int, altura: int, fmt: str = "PNG", mode: str = "RGBA") -> str:
    """Cria uma imagem válida em memória e retorna como data URL Base64."""
    cor_fundo = (0, 0, 0, 0) if mode == "RGBA" else (255, 255, 255)
    img = PILImage.new(mode, (largura, altura), cor_fundo)
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, largura - 5, altura - 5], fill=(217, 100, 43))
    draw.ellipse([10, 10, min(largura, altura) - 10, min(largura, altura) - 10], fill=(35, 30, 27))

    buf = io.BytesIO()
    img.save(buf, format=fmt)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = "jpeg" if fmt.upper() == "JPEG" else fmt.lower()
    return f"data:image/{mime};base64,{b64}"


def _contar_paginas_pdf(pdf_bytes: bytes) -> int:
    """Conta páginas de um PDF gerado pelo ReportLab via objetos /Type /Page."""
    return len(re.findall(rb"/Type\s*/Page\b(?!s)", pdf_bytes))


class ReportGenerationSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_hash = database._hash_senha("AdminForte#2026")

    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module._rate_limit_buckets.clear()
        app_module._lockout_mem_buckets.clear()
        self.client = app_module.app.test_client()
        self.https_url = "https://app.budgetcontrol.local"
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

    def _autenticar_admin(self):
        with patch.object(database, "preaquecer_pool_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp_get = self.client.get("/login", base_url=self.https_url)
        self.assertEqual(resp_get.status_code, 200)
        with self.client.session_transaction(base_url=self.https_url) as sess:
            csrf = sess.get("_csrf_token")
        with patch.object(database, "buscar_usuario_por_username", return_value=self.admin_row), \
             patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "atualizar_ultimo_acesso_async"), \
             patch.object(database, "obter_configuracao_empresa", return_value=dict(database.EMPRESA_CONFIG_PADRAO)):
            resp_post = self.client.post(
                "/login",
                data={"username": "admin", "senha": "AdminForte#2026", "_csrf_token": csrf},
                base_url=self.https_url,
            )
        self.assertEqual(resp_post.status_code, 302)

    def test_01_logo_upload_proporcao_e_centralizacao(self):
        casos = [
            (240, 240, "PNG", "RGBA"),
            (480, 120, "PNG", "RGBA"),
            (360, 180, "JPEG", "RGB"),
            (300, 100, "WEBP", "RGBA"),
        ]
        for w, h, fmt, mode in casos:
            with self.subTest(w=w, h=h, fmt=fmt):
                data_url = _gerar_data_url(w, h, fmt=fmt, mode=mode)
                logo = report._construir_logo_imagem(data_url)
                self.assertIsNotNone(logo)
                self.assertEqual(logo.hAlign, "CENTER")
                self.assertLessEqual(logo.drawWidth, report.MAX_LOGO_W + 0.01)
                self.assertLessEqual(logo.drawHeight, report.MAX_LOGO_H + 0.01)
                proporcao_orig = w / h
                proporcao_pdf = logo.drawWidth / logo.drawHeight
                self.assertAlmostEqual(proporcao_pdf, proporcao_orig, delta=0.02)

    def test_02_todos_os_10_presets_e_fallback_desconhecido(self):
        presets = list(database.ICONES_EMPRESA_PRESET_VALIDOS) + ["icone_inexistente"]
        self.assertEqual(len(database.ICONES_EMPRESA_PRESET_VALIDOS), 10)
        for preset in presets:
            with self.subTest(preset=preset):
                emblema = report._construir_emblema_preset(preset)
                self.assertEqual(emblema.hAlign, "CENTER")
                buf = io.BytesIO()
                report.gerar_pdf_resumo(
                    dados=[["Janeiro/2026", "R$ 10.000,00", "R$ 5.000,00", "50,00%", "Dentro do orçamento"]],
                    periodo_texto="01/01/2026 a 31/01/2026",
                    arquivo_destino=buf,
                    empresa_config={
                        "nome_empresa": "Empresa Teste",
                        "icone_tipo": "preset",
                        "icone_preset": preset,
                        "icone_imagem": None,
                    },
                )
                pdf_bytes = buf.getvalue()
                self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
                self.assertGreater(len(pdf_bytes), 1500)

    def test_03_fallback_seguro_para_logo_corrompida_ou_oversized(self):
        oversized_png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (301 * 1024)).decode()
        invalidos = [
            "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
            "data:image/png;base64,!!!invalido!!!",
            "data:image/png;base64," + base64.b64encode(b"nao-e-png").decode(),
            "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\ntruncado").decode(),
            oversized_png,
        ]
        for payload in invalidos:
            with self.subTest(prefixo=payload[:40]):
                self.assertIsNone(report._construir_logo_imagem(payload))
                buf = io.BytesIO()
                report.gerar_pdf_detalhado(
                    despesas=[],
                    periodo_texto="01/01/2026 a 31/01/2026",
                    arquivo_destino=buf,
                    empresa_config={
                        "nome_empresa": "Fallback Corp",
                        "icone_tipo": "upload",
                        "icone_preset": "escudo",
                        "icone_imagem": payload,
                    },
                )
                self.assertTrue(buf.getvalue().startswith(b"%PDF-"))

    def test_04_tres_relatorios_e_criar_pdf_validos(self):
        logo_h = _gerar_data_url(480, 140, fmt="PNG", mode="RGBA")
        empresa_cfg = {
            "nome_empresa": "Acme <Tecnologia> & Co. 'S/A'",
            "icone_tipo": "upload",
            "icone_preset": "predio",
            "icone_imagem": logo_h,
        }
        filtros_xss = [
            ("Setor Resp.", "<TI & Infra>"),
            ("Fornecedor", "AWS \"Cloud\" & Sons"),
        ]

        # 1) Resumo (com 5 colunas e com 6 colunas)
        buf_res5 = io.BytesIO()
        report.gerar_pdf_resumo(
            dados=[
                ["Janeiro", "R$ 10.000,00", "R$ 7.500,00", "75,00%", "Dentro do orçamento"],
                ["Fevereiro", "R$ 10.000,00", "R$ 8.500,00", "85,00%", "Perto do orçamento"],
                ["Março", "R$ 10.000,00", "R$ 11.200,00", "112,00%", "Acima do orçamento"],
            ],
            periodo_texto="01/01/2026 a 31/03/2026",
            arquivo_destino=buf_res5,
            empresa_config=empresa_cfg,
            filtros_ativos=filtros_xss,
        )
        self.assertTrue(buf_res5.getvalue().startswith(b"%PDF-"))

        buf_res6 = io.BytesIO()
        report.gerar_pdf_resumo(
            dados=[
                ["Janeiro/2026", "R$ 10.000,00", "R$ 7.500,00", "R$ 2.500,00", "75,00%", "Dentro do orçamento"],
            ],
            periodo_texto="01/01/2026 a 31/01/2026",
            arquivo_destino=buf_res6,
            empresa_config=empresa_cfg,
            filtros_ativos=filtros_xss,
            resumo_kpis={
                "total_orcado": 10000.0,
                "total_orcado_fmt": "R$ 10.000,00",
                "total_gasto": 7500.0,
                "total_gasto_fmt": "R$ 7.500,00",
                "saldo": 2500.0,
                "saldo_fmt": "R$ 2.500,00",
                "percentual": 75.0,
                "percentual_fmt": "75,00%",
                "status": "Dentro do orçamento",
            },
        )
        self.assertTrue(buf_res6.getvalue().startswith(b"%PDF-"))

        # 2) Detalhado com escape XML
        buf_det = io.BytesIO()
        report.gerar_pdf_detalhado(
            despesas=[
                {
                    "data": "10/01/2026",
                    "descricao": "<script>alert(1)</script> Licença & Suporte",
                    "setor": "TI & Dados",
                    "setor_destino": "Operações",
                    "fornecedor": "Vendor <A>",
                    "categoria": "Software",
                    "destino": "SaaS",
                    "valor": 1250.5,
                    "valor_fmt": "R$ 1.250,50",
                }
            ],
            periodo_texto="01/01/2026 a 31/01/2026",
            total_gasto="R$ 1.250,50",
            arquivo_destino=buf_det,
            empresa_config=empresa_cfg,
            filtros_ativos=filtros_xss,
        )
        self.assertTrue(buf_det.getvalue().startswith(b"%PDF-"))

        # 3) Resumo por Setor
        buf_set = io.BytesIO()
        report.gerar_pdf_resumo_setores(
            setores=[
                {
                    "setor_nome": "TI & Infraestrutura",
                    "total_orcado": 50000,
                    "total_gasto": 45000,
                    "total_orcado_fmt": "R$ 50.000,00",
                    "total_gasto_fmt": "R$ 45.000,00",
                    "saldo_fmt": "R$ 5.000,00",
                    "percentual_fmt": "90,00%",
                    "status": "Perto do orçamento",
                },
                {
                    "setor_nome": "Marketing",
                    "total_orcado": 0,
                    "total_gasto": 0,
                    "total_orcado_fmt": "R$ 0,00",
                    "total_gasto_fmt": "R$ 0,00",
                    "saldo_fmt": "R$ 0,00",
                    "percentual_fmt": "0,00%",
                    "status": "Sem orçamento",
                },
            ],
            ano=2026,
            total_orcado_fmt="R$ 50.000,00",
            total_gasto_fmt="R$ 45.000,00",
            saldo_geral_fmt="R$ 5.000,00",
            percentual_geral_fmt="90,00%",
            status_geral="Perto do orçamento",
            arquivo_destino=buf_set,
            empresa_config=empresa_cfg,
        )
        self.assertTrue(buf_set.getvalue().startswith(b"%PDF-"))

        # 4) criar_pdf legado
        with tempfile.TemporaryDirectory() as tmpdir:
            caminho = str(Path(tmpdir) / "cli_teste.pdf")
            with patch.object(report.config, "ARQUIVO_PDF", caminho):
                report.criar_pdf(
                    [["Janeiro", "R$ 10.000,00", "R$ 4.000,00", "40,00%", "Dentro do orçamento"]],
                    empresa_config=empresa_cfg,
                )
            conteudo = Path(caminho).read_bytes()
            self.assertTrue(conteudo.startswith(b"%PDF-"))

    def test_05_estado_vazio_e_multipagina(self):
        for fn in (
            lambda buf: report.gerar_pdf_resumo([], "01/01/2026 a 31/01/2026", arquivo_destino=buf),
            lambda buf: report.gerar_pdf_detalhado([], "01/01/2026 a 31/01/2026", arquivo_destino=buf),
            lambda buf: report.gerar_pdf_resumo_setores([], 2026, arquivo_destino=buf),
        ):
            buf = io.BytesIO()
            fn(buf)
            pdf_bytes = buf.getvalue()
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
            self.assertEqual(_contar_paginas_pdf(pdf_bytes), 1)

        despesas_80 = [
            {
                "data": f"{(i % 28) + 1:02d}/01/2026",
                "descricao": f"Despesa corporativa recorrente número {i:02d} — serviço contratado",
                "setor": "Tecnologia",
                "setor_destino": "Operações",
                "fornecedor": "Fornecedor Alpha Ltda",
                "categoria": "Infraestrutura",
                "destino": "Produção",
                "valor": 100.0 + i,
                "valor_fmt": report._fmt_moeda_br(100.0 + i),
            }
            for i in range(1, 81)
        ]
        buf_multi = io.BytesIO()
        report.gerar_pdf_detalhado(
            despesas=despesas_80,
            periodo_texto="01/01/2026 a 31/01/2026",
            total_gasto=report._fmt_moeda_br(sum(d["valor"] for d in despesas_80)),
            arquivo_destino=buf_multi,
        )
        pdf_multi = buf_multi.getvalue()
        self.assertTrue(pdf_multi.startswith(b"%PDF-"))
        self.assertGreaterEqual(_contar_paginas_pdf(pdf_multi), 2)

    def test_06_database_logo_300kb_e_buscar_nomes_filtros_sem_conexao(self):
        png_ok = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (200 * 1024)).decode()
        self.assertEqual(database._validar_imagem_logo_data_url(png_ok), png_ok)

        png_grande = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * (301 * 1024)).decode()
        with self.assertRaises(ValueError):
            database._validar_imagem_logo_data_url(png_grande)

        with patch.object(database, "get_db_connection", side_effect=AssertionError("Não deveria abrir conexão")):
            self.assertEqual(database.buscar_nomes_filtros(), [])

    def test_07_rotas_flask_exportar_pdf_repassam_empresa_e_filtros(self):
        self._autenticar_admin()
        empresa_custom = {
            "nome_empresa": "Delta Industrial",
            "icone_tipo": "preset",
            "icone_preset": "industria",
            "icone_imagem": None,
        }
        meses_mock = [{
            "mes": "Janeiro/2026",
            "orcado": 10000.0,
            "orcado_fmt": "R$ 10.000,00",
            "gasto": 6000.0,
            "gasto_fmt": "R$ 6.000,00",
            "saldo": 4000.0,
            "saldo_fmt": "R$ 4.000,00",
            "percentual": 60.0,
            "percentual_fmt": "60,00%",
            "status": "Dentro do orçamento",
        }]
        despesas_mock = [{
            "data": "15/01/2026",
            "descricao": "Compra de insumos",
            "setor": "TI",
            "setor_destino": "TI",
            "fornecedor": "AWS",
            "categoria": "Cloud",
            "destino": "SaaS",
            "valor": 500.0,
            "valor_fmt": "R$ 500,00",
        }]
        setores_mock = [{
            "setor_nome": "TI",
            "total_orcado": 20000.0,
            "total_gasto": 10000.0,
            "total_orcado_fmt": "R$ 20.000,00",
            "total_gasto_fmt": "R$ 10.000,00",
            "saldo_fmt": "R$ 10.000,00",
            "percentual_fmt": "50,00%",
            "status": "Dentro do orçamento",
        }]
        filtros_mock = [("Setor Resp.", "TI")]

        with patch.object(database, "buscar_usuario_por_username_por_id", return_value=self.admin_row), \
             patch.object(database, "obter_configuracao_empresa", return_value=empresa_custom), \
             patch.object(database, "buscar_nomes_filtros", return_value=filtros_mock), \
             patch.object(database, "buscar_dados_periodo", return_value=meses_mock), \
             patch.object(database, "buscar_despesas_periodo", return_value=despesas_mock), \
             patch.object(database, "buscar_resumo_orcamentos_setores", return_value=setores_mock):

            with patch.object(report, "gerar_pdf_resumo", wraps=report.gerar_pdf_resumo) as spy_res:
                r1 = self.client.get("/api/exportar-pdf?visao=resumida&setor_id=1", base_url=self.https_url)
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.mimetype, "application/pdf")
                self.assertTrue(r1.data.startswith(b"%PDF-"))
                self.assertEqual(spy_res.call_args.kwargs["empresa_config"], empresa_custom)
                self.assertEqual(spy_res.call_args.kwargs["filtros_ativos"], filtros_mock)
                self.assertIn("resumo_kpis", spy_res.call_args.kwargs)

            with patch.object(report, "gerar_pdf_detalhado", wraps=report.gerar_pdf_detalhado) as spy_det:
                r2 = self.client.get("/api/exportar-pdf?visao=detalhada&setor_id=1", base_url=self.https_url)
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.mimetype, "application/pdf")
                self.assertTrue(r2.data.startswith(b"%PDF-"))
                self.assertEqual(spy_det.call_args.kwargs["empresa_config"], empresa_custom)
                self.assertEqual(spy_det.call_args.kwargs["filtros_ativos"], filtros_mock)

            with patch.object(report, "gerar_pdf_resumo_setores", wraps=report.gerar_pdf_resumo_setores) as spy_set:
                r3 = self.client.get("/api/orcamentos-setor/resumo/exportar-pdf?ano=2026", base_url=self.https_url)
                self.assertEqual(r3.status_code, 200)
                self.assertEqual(r3.mimetype, "application/pdf")
                self.assertTrue(r3.data.startswith(b"%PDF-"))
                self.assertEqual(spy_set.call_args.kwargs["empresa_config"], empresa_custom)


if __name__ == "__main__":
    unittest.main()
