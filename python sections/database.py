import base64
import calendar
from contextlib import contextmanager
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import threading
import time
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal
import psycopg2
from psycopg2 import extensions as _pg_ext
from psycopg2 import pool
import bcrypt
import config
import password_validation


log = logging.getLogger(__name__)

# ── Pool de Conexões (Fork-Safe para Gunicorn/Render) e Cache de Sessão ──────
_db_pool: pool.ThreadedConnectionPool | None = None
_pool_pid: int | None = None
_pool_lock = threading.Lock()
_preaquecimento_pid: int | None = None
_conn_last_used: dict[int, float] = {}
_CONN_IDLE_CHECK_SECONDS = 15.0
MAX_DESPESAS_POR_CONSULTA = 10_000
_TIMEOUT_CONSULTA_RELATORIO_MS = 15_000

_user_cache: dict[int, tuple[float, dict]] = {}
_user_cache_lock = threading.Lock()
_USER_CACHE_TTL = config.USER_CACHE_TTL  # 0.0 por padrão para evitar dessincronização entre workers Gunicorn

# Hash constante (gerado em memória/aleatório, sem senha conhecida) para mitigar Timing Attack no login
_DUMMY_BCRYPT_HASH = bcrypt.hashpw(secrets.token_bytes(32), bcrypt.gensalt(12)).decode("utf-8")


def _obter_pool() -> pool.ThreadedConnectionPool:
    """
    Inicializa sob demanda (lazy) e retorna o pool thread-safe de conexões PostgreSQL.
    Garante isolamento por PID (fork-safe) para evitar corrupção de sockets SSL ou deadlock no Gunicorn/Render.
    """
    global _db_pool, _pool_pid
    pid_atual = os.getpid()
    if _db_pool is None or _pool_pid != pid_atual:
        with _pool_lock:
            if _db_pool is None or _pool_pid != pid_atual:
                _db_pool = pool.ThreadedConnectionPool(
                    minconn=1,
                    maxconn=10,
                    host=config.DB_HOST,
                    port=config.DB_PORT,
                    dbname=config.DB_NAME,
                    user=config.DB_USER,
                    password=config.DB_PASSWORD,
                    sslmode="require",
                    connect_timeout=15,
                    keepalives=1,
                    keepalives_idle=20,
                    keepalives_interval=10,
                    keepalives_count=3,
                )
                _pool_pid = pid_atual
    return _db_pool


def preaquecer_pool_async() -> None:
    """
    Pré-aquece o pool de conexões PostgreSQL/SSL em segundo plano (daemon thread)
    quando a tela de login é aberta, garantindo que o handshake TCP/TLS com o Supabase
    já esteja pronto no worker atual antes do usuário enviar a senha.
    """
    global _preaquecimento_pid
    pid_atual = os.getpid()
    if (_db_pool is not None and _pool_pid == pid_atual) or _preaquecimento_pid == pid_atual:
        return
    _preaquecimento_pid = pid_atual

    def _worker():
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1;")
        except Exception as e:
            log.debug(f"Pré-aquecimento do pool ignorado: {e}")

    threading.Thread(target=_worker, daemon=True, name="db-pool-warmup").start()


def invalidar_cache_usuario(user_id: int | None = None) -> None:
    """Remove um usuário específico (ou todos) do cache em memória do user_loader."""
    with _user_cache_lock:
        if user_id is None:
            _user_cache.clear()
        else:
            _user_cache.pop(int(user_id), None)


def _validar_valor_monetario(valor: float, permitir_zero: bool = False) -> float:
    """Garante que o valor numérico seja finito (não NaN/Inf) e dentro de limites válidos."""
    try:
        num = float(valor)
    except (ValueError, TypeError):
        raise ValueError("Valor numérico inválido.")
    if not math.isfinite(num):
        raise ValueError("Valor numérico inválido.")
    if permitir_zero:
        if num < 0:
            raise ValueError("O valor não pode ser negativo.")
    else:
        if num <= 0:
            raise ValueError("O valor deve ser maior que zero.")
    if num > 999_999_999.99:
        raise ValueError("O valor informado excede o limite máximo permitido.")
    return round(num, 2)


MESES_PT = {
    1: "Janeiro",   2: "Fevereiro",  3: "Março",
    4: "Abril",     5: "Maio",       6: "Junho",
    7: "Julho",     8: "Agosto",     9: "Setembro",
    10: "Outubro",  11: "Novembro",  12: "Dezembro",
}


def _fmt_moeda(valor) -> str:
    """Formata um valor numérico como moeda brasileira (R$ 1.234,56)."""
    if valor is None:
        return "R$ 0,00"
    num = float(valor)
    inteiro = int(abs(num))
    centavos = round((abs(num) - inteiro) * 100)
    parte_inteira = f"{inteiro:,}".replace(",", ".")
    sinal = "-" if num < 0 else ""
    return f"{sinal}R$ {parte_inteira},{centavos:02d}"


def _fmt_percentual(valor) -> str:
    """Formata um valor numérico como percentual com vírgula (ex: 75,30%)."""
    if valor is None:
        return "0,00%"
    texto = f"{float(valor):.2f}".replace(".", ",")
    return f"{texto}%"


def calcular_status_orcamento(pct: float, orcado: float = 0, gasto: float = 0) -> str:
    """
    Retorna o status baseado no percentual do orçamento:
    - Abaixo de 80%: "Dentro do orçamento"
    - Entre 80% e 99%: "Perto do orçamento"
    - 100% ou mais: "Acima do orçamento"
    """
    pct_val = float(pct or 0)
    orc_val = float(orcado or 0)
    gst_val = float(gasto or 0)

    if orc_val <= 0 and gst_val > 0:
        return "Acima do orçamento"
    if pct_val >= 100:
        return "Acima do orçamento"
    if pct_val >= 80:
        return "Perto do orçamento"
    return "Dentro do orçamento"


def _preparar_conexao(db_pool: pool.ThreadedConnectionPool, conn):
    """
    Garante que a conexão retirada do pool esteja viva, limpa e em autocommit=True.
    Se a conexão ficou ociosa por mais de _CONN_IDLE_CHECK_SECONDS e foi encerrada
    pelo Supabase/Render NAT, descarta-a e abre uma nova conexão transparente.
    """
    agora = time.monotonic()
    for _ in range(2):
        try:
            if conn.closed:
                db_pool.putconn(conn, close=True)
                conn = db_pool.getconn()
            if conn.info.transaction_status != _pg_ext.TRANSACTION_STATUS_IDLE:
                conn.rollback()
            if not conn.autocommit:
                conn.autocommit = True

            ultimo_uso = _conn_last_used.get(id(conn), 0.0)
            if ultimo_uso > 0.0 and (agora - ultimo_uso) >= _CONN_IDLE_CHECK_SECONDS:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1;")
            return conn
        except Exception:
            try:
                _conn_last_used.pop(id(conn), None)
                db_pool.putconn(conn, close=True)
            except Exception:
                pass
            conn = db_pool.getconn()
            if not conn.autocommit:
                conn.autocommit = True
    return conn


@contextmanager
def get_db_connection():
    """
    Obtém uma conexão do pool PostgreSQL/Supabase com autocommit ativado
    (evitando roundtrips extras de BEGIN/COMMIT em cada consulta remota)
    e a devolve automaticamente ao final do bloco.
    """
    db_pool = _obter_pool()
    conn = db_pool.getconn()
    try:
        conn = _preparar_conexao(db_pool, conn)
        yield conn
        _conn_last_used[id(conn)] = time.monotonic()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        # Se a conexão caiu no servidor remoto, descarta do pool
        if conn is not None:
            _conn_last_used.pop(id(conn), None)
            try:
                db_pool.putconn(conn, close=True)
            except Exception:
                pass
            conn = None
        raise
    finally:
        if conn is not None:
            try:
                if not conn.closed and conn.info.transaction_status != _pg_ext.TRANSACTION_STATUS_IDLE:
                    conn.rollback()
            except Exception:
                pass
            try:
                db_pool.putconn(conn, close=bool(conn.closed))
            except Exception:
                pass


@contextmanager
def _get_db_transaction():
    """Abre uma transação explícita e restaura o modo autocommit do pool ao sair."""
    with get_db_connection() as conn:
        autocommit_original = conn.autocommit
        if autocommit_original:
            conn.autocommit = False
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            if conn.autocommit != autocommit_original:
                conn.autocommit = autocommit_original


def _configurar_timeout_relatorio(cur) -> None:
    """Aplica timeout local à transação corrente sem alterar a conexão do pool."""
    cur.execute("SELECT set_config('statement_timeout', %s, true);", (f"{_TIMEOUT_CONSULTA_RELATORIO_MS}ms",))


def buscar_anos() -> list[int]:
    """Retorna a lista de anos disponíveis no banco ordenados de forma decrescente."""
    query = """
        SELECT DISTINCT ano FROM (
            SELECT ano FROM orcamentos_anuais
            UNION
            SELECT EXTRACT(YEAR FROM data_compra)::integer AS ano FROM despesas WHERE data_compra IS NOT NULL
        ) AS anos_unificados
        WHERE ano IS NOT NULL
        ORDER BY ano DESC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                return [int(row[0]) for row in cur.fetchall()]
    except Exception as e:
        log.error(f"Erro ao buscar anos: {e}")
        return [2026, 2025]


# ── Setores (Departamentos / Centros de Custo da Empresa) ─────────────────────

def buscar_setores() -> list[dict]:
    """Retorna lista de setores com estatísticas de despesas."""
    _garantir_coluna_setor_destino()
    query = """
        SELECT s.id,
               s.nome,
               COALESCE(s.descricao, '') AS descricao,
               COUNT(d.id) AS total_despesas,
               COALESCE(SUM(d.valor), 0) AS total_gasto,
               COALESCE(s.realiza_compras, true) AS realiza_compras
        FROM setores s
        LEFT JOIN despesas d ON d.setor_id = s.id
        GROUP BY s.id, s.nome, s.descricao, s.realiza_compras
        ORDER BY s.nome ASC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                return [
                    {
                        "id": r[0],
                        "nome": r[1],
                        "descricao": r[2],
                        "total_despesas": r[3],
                        "total_gasto": float(r[4]),
                        "total_gasto_fmt": _fmt_moeda(r[4]),
                        "realiza_compras": bool(r[5]),
                    }
                    for r in rows
                ]
    except Exception as e:
        log.error(f"Erro ao buscar setores: {e}")
        return []


def cadastrar_setor(nome: str, descricao: str = "", realiza_compras: bool = True) -> dict:
    """Insere um novo setor no banco de dados."""
    _garantir_coluna_setor_destino()
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("O nome do setor é obrigatório.")

    query = """
        INSERT INTO setores (nome, descricao, realiza_compras)
        VALUES (%s, %s, %s)
        RETURNING id, nome, descricao, realiza_compras;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (nome, descricao.strip(), bool(realiza_compras)))
                r = cur.fetchone()
                conn.commit()
                return {
                    "id": r[0],
                    "nome": r[1],
                    "descricao": r[2],
                    "realiza_compras": bool(r[3]),
                    "total_despesas": 0,
                    "total_gasto": 0,
                    "total_gasto_fmt": "R$ 0,00",
                }
    except Exception as e:
        log.error(f"Erro ao cadastrar setor: {e}")
        raise


def atualizar_setor(setor_id: int, nome: str, descricao: str = "", realiza_compras: bool = True) -> dict:
    """Atualiza um setor existente."""
    _garantir_coluna_setor_destino()
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("O nome do setor é obrigatório.")

    query = """
        UPDATE setores
        SET nome = %s, descricao = %s, realiza_compras = %s
        WHERE id = %s
        RETURNING id, nome, descricao, realiza_compras;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (nome, descricao.strip(), bool(realiza_compras), setor_id))
                r = cur.fetchone()
                if not r:
                    raise ValueError("Setor não encontrado.")
                conn.commit()
                return {"id": r[0], "nome": r[1], "descricao": r[2], "realiza_compras": bool(r[3])}
    except Exception as e:
        log.error(f"Erro ao atualizar setor: {e}")
        raise


def excluir_setor(setor_id: int) -> dict:
    """Exclui um setor caso não haja despesas vinculadas a ele."""
    _garantir_coluna_setor_destino()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM despesas WHERE setor_id = %s OR setor_destino_id = %s;",
                (setor_id, setor_id),
            )
            qtd = cur.fetchone()[0]
            if qtd > 0:
                raise ValueError(
                    f"Não é possível excluir o setor pois existem {qtd} despesa(s) vinculada(s) a ele. "
                    "Exclua ou reatribua as despesas primeiro."
                )

            cur.execute("DELETE FROM setores WHERE id = %s RETURNING id, nome;", (setor_id,))
            r = cur.fetchone()
            if not r:
                raise ValueError("Setor não encontrado.")
            conn.commit()
            return {"id": r[0], "nome": r[1]}


# ── Fornecedores (Onde foi gasto o dinheiro) ──────────────────────────────────

def buscar_fornecedores() -> list[dict]:
    """Retorna lista de fornecedores com estatísticas de despesas."""
    query = """
        SELECT f.id,
               f.nome,
               COALESCE(f.descricao, '') AS descricao,
               COUNT(d.id) AS total_despesas,
               COALESCE(SUM(d.valor), 0) AS total_gasto
        FROM fornecedores f
        LEFT JOIN despesas d ON d.fornecedor_id = f.id
        GROUP BY f.id, f.nome, f.descricao
        ORDER BY f.nome ASC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                return [
                    {
                        "id": r[0],
                        "nome": r[1],
                        "descricao": r[2],
                        "total_despesas": r[3],
                        "total_gasto": float(r[4]),
                        "total_gasto_fmt": _fmt_moeda(r[4]),
                    }
                    for r in rows
                ]
    except Exception as e:
        log.error(f"Erro ao buscar fornecedores: {e}")
        return []


def cadastrar_fornecedor(nome: str, descricao: str = "") -> dict:
    """Insere um novo fornecedor."""
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("O nome do fornecedor é obrigatório.")

    query = """
        INSERT INTO fornecedores (nome, descricao)
        VALUES (%s, %s)
        RETURNING id, nome, descricao;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (nome, descricao.strip()))
                r = cur.fetchone()
                conn.commit()
                return {"id": r[0], "nome": r[1], "descricao": r[2], "total_despesas": 0, "total_gasto": 0, "total_gasto_fmt": "R$ 0,00"}
    except Exception as e:
        log.error(f"Erro ao cadastrar fornecedor: {e}")
        raise


def atualizar_fornecedor(fornecedor_id: int, nome: str, descricao: str = "") -> dict:
    """Atualiza dados de um fornecedor."""
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("O nome do fornecedor é obrigatório.")

    query = """
        UPDATE fornecedores
        SET nome = %s, descricao = %s
        WHERE id = %s
        RETURNING id, nome, descricao;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (nome, descricao.strip(), fornecedor_id))
                r = cur.fetchone()
                if not r:
                    raise ValueError("Fornecedor não encontrado.")
                conn.commit()
                return {"id": r[0], "nome": r[1], "descricao": r[2]}
    except Exception as e:
        log.error(f"Erro ao atualizar fornecedor: {e}")
        raise


def excluir_fornecedor(fornecedor_id: int) -> dict:
    """Exclui um fornecedor caso não haja despesas vinculadas."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM despesas WHERE fornecedor_id = %s;", (fornecedor_id,))
            qtd = cur.fetchone()[0]
            if qtd > 0:
                raise ValueError(
                    f"Não é possível excluir este fornecedor pois existem {qtd} despesa(s) vinculada(s) a ele. "
                    "Exclua ou reatribua as despesas primeiro."
                )

            cur.execute("DELETE FROM fornecedores WHERE id = %s RETURNING id, nome;", (fornecedor_id,))
            r = cur.fetchone()
            if not r:
                raise ValueError("Fornecedor não encontrado.")
            conn.commit()
            return {"id": r[0], "nome": r[1]}


# ── Categorias (Tabela rubricas) ──────────────────────────────────────────────

def buscar_categorias() -> list[dict]:
    """Retorna lista de categorias de despesas (armazenadas em rubricas) com estatísticas."""
    query = """
        SELECT r.id,
               r.nome,
               COALESCE(r.descricao, '') AS descricao,
               COUNT(d.id) AS total_despesas,
               COALESCE(SUM(d.valor), 0) AS total_gasto
        FROM rubricas r
        LEFT JOIN despesas d ON d.rubrica_id = r.id
        GROUP BY r.id, r.nome, r.descricao
        ORDER BY r.nome ASC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                return [
                    {
                        "id": r[0],
                        "nome": r[1],
                        "descricao": r[2],
                        "total_despesas": r[3],
                        "total_gasto": float(r[4]),
                        "total_gasto_fmt": _fmt_moeda(r[4]),
                    }
                    for r in rows
                ]
    except Exception as e:
        log.error(f"Erro ao buscar categorias: {e}")
        return []


def cadastrar_categoria(nome: str, descricao: str = "") -> dict:
    """Insere uma nova categoria (rubrica)."""
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("O nome da categoria é obrigatório.")

    query = """
        INSERT INTO rubricas (nome, descricao)
        VALUES (%s, %s)
        RETURNING id, nome, descricao;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (nome, descricao.strip()))
                r = cur.fetchone()
                conn.commit()
                return {"id": r[0], "nome": r[1], "descricao": r[2], "total_despesas": 0, "total_gasto": 0, "total_gasto_fmt": "R$ 0,00"}
    except Exception as e:
        log.error(f"Erro ao cadastrar categoria: {e}")
        raise


def atualizar_categoria(categoria_id: int, nome: str, descricao: str = "") -> dict:
    """Atualiza dados de uma categoria."""
    nome = (nome or "").strip()
    if not nome:
        raise ValueError("O nome da categoria é obrigatório.")

    query = """
        UPDATE rubricas
        SET nome = %s, descricao = %s
        WHERE id = %s
        RETURNING id, nome, descricao;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (nome, descricao.strip(), categoria_id))
                r = cur.fetchone()
                if not r:
                    raise ValueError("Categoria não encontrada.")
                conn.commit()
                return {"id": r[0], "nome": r[1], "descricao": r[2]}
    except Exception as e:
        log.error(f"Erro ao atualizar categoria: {e}")
        raise


def excluir_categoria(categoria_id: int) -> dict:
    """Exclui uma categoria caso não haja despesas vinculadas a ela."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM despesas WHERE rubrica_id = %s;", (categoria_id,))
            qtd = cur.fetchone()[0]
            if qtd > 0:
                raise ValueError(
                    f"Não é possível excluir esta categoria pois existem {qtd} despesa(s) vinculada(s) a ela. "
                    "Exclua ou reatribua as despesas primeiro."
                )

            cur.execute("DELETE FROM rubricas WHERE id = %s RETURNING id, nome;", (categoria_id,))
            r = cur.fetchone()
            if not r:
                raise ValueError("Categoria não encontrada.")
            conn.commit()
            return {"id": r[0], "nome": r[1]}


buscar_rubricas = buscar_categorias
buscar_destinos = buscar_categorias


def buscar_nomes_filtros(
    setor_id: int | None = None,
    setor_destino_id: int | None = None,
    fornecedor_id: int | None = None,
    categoria_id: int | None = None,
) -> list[tuple[str, str]]:
    """
    Resolve os nomes legíveis dos filtros ativos para exibição nos relatórios PDF.
    Retorna lista vazia imediatamente (sem abrir conexão) quando nenhum filtro está ativo.
    """
    if not any((setor_id, setor_destino_id, fornecedor_id, categoria_id)):
        return []

    filtros: list[tuple[str, str]] = []
    nomes_setor_cache: dict[int, str] = {}

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if setor_id:
                cur.execute("SELECT nome FROM setores WHERE id = %s LIMIT 1;", (int(setor_id),))
                row = cur.fetchone()
                if row and row[0]:
                    nomes_setor_cache[int(setor_id)] = str(row[0])
                    filtros.append(("Setor Resp.", str(row[0])))

            if setor_destino_id:
                sid_dest = int(setor_destino_id)
                if sid_dest in nomes_setor_cache:
                    filtros.append(("Setor Dest.", nomes_setor_cache[sid_dest]))
                else:
                    cur.execute("SELECT nome FROM setores WHERE id = %s LIMIT 1;", (sid_dest,))
                    row = cur.fetchone()
                    if row and row[0]:
                        nomes_setor_cache[sid_dest] = str(row[0])
                        filtros.append(("Setor Dest.", str(row[0])))

            if fornecedor_id:
                cur.execute("SELECT nome FROM fornecedores WHERE id = %s LIMIT 1;", (int(fornecedor_id),))
                row = cur.fetchone()
                if row and row[0]:
                    filtros.append(("Fornecedor", str(row[0])))

            if categoria_id:
                cur.execute("SELECT nome FROM rubricas WHERE id = %s LIMIT 1;", (int(categoria_id),))
                row = cur.fetchone()
                if row and row[0]:
                    filtros.append(("Categoria", str(row[0])))

    return filtros


def buscar_listas_auxiliares() -> dict:
    """
    Carrega setores, fornecedores e categorias em uma única query SQL unificada
    com GROUPING SETS, reduzindo 3 varreduras e 3 roundtrips de rede para apenas 1.
    """
    _garantir_coluna_setor_destino()
    query = """
        WITH agg AS (
            SELECT
                GROUPING(setor_id, fornecedor_id, rubrica_id) AS grp,
                setor_id,
                fornecedor_id,
                rubrica_id,
                COUNT(id) AS total_despesas,
                COALESCE(SUM(valor), 0) AS total_gasto
            FROM despesas
            GROUP BY GROUPING SETS ((setor_id), (fornecedor_id), (rubrica_id))
        )
        SELECT 'setor' AS tipo, s.id, s.nome, COALESCE(s.descricao, '') AS descricao,
               COALESCE(a.total_despesas, 0) AS total_despesas, COALESCE(a.total_gasto, 0) AS total_gasto,
               COALESCE(s.realiza_compras, true) AS realiza_compras
        FROM setores s
        LEFT JOIN agg a ON a.grp = 3 AND a.setor_id = s.id
        UNION ALL
        SELECT 'fornecedor' AS tipo, f.id, f.nome, COALESCE(f.descricao, '') AS descricao,
               COALESCE(a.total_despesas, 0) AS total_despesas, COALESCE(a.total_gasto, 0) AS total_gasto,
               true AS realiza_compras
        FROM fornecedores f
        LEFT JOIN agg a ON a.grp = 5 AND a.fornecedor_id = f.id
        UNION ALL
        SELECT 'categoria' AS tipo, r.id, r.nome, COALESCE(r.descricao, '') AS descricao,
               COALESCE(a.total_despesas, 0) AS total_despesas, COALESCE(a.total_gasto, 0) AS total_gasto,
               true AS realiza_compras
        FROM rubricas r
        LEFT JOIN agg a ON a.grp = 6 AND a.rubrica_id = r.id
        ORDER BY tipo ASC, nome ASC;
    """
    setores = []
    fornecedores = []
    categorias = []
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                for tipo_item, item_id, nome, descricao, total_despesas, total_gasto, realiza_compras in cur.fetchall():
                    gasto_num = float(total_gasto or 0)
                    registro = {
                        "id": item_id,
                        "nome": nome,
                        "descricao": descricao,
                        "total_despesas": int(total_despesas or 0),
                        "total_gasto": gasto_num,
                        "total_gasto_fmt": _fmt_moeda(gasto_num),
                    }
                    if tipo_item == "setor":
                        registro["realiza_compras"] = bool(realiza_compras)
                        setores.append(registro)
                    elif tipo_item == "fornecedor":
                        fornecedores.append(registro)
                    else:
                        categorias.append(registro)

        return {
            "setores": setores,
            "fornecedores": fornecedores,
            "categorias": categorias,
        }
    except Exception as e:
        log.error(f"Erro ao buscar listas auxiliares consolidadas: {e}")
        return {"setores": [], "fornecedores": [], "categorias": []}


# ── Orçamentos por Setor (orcamentos_setores) ─────────────────────────────────

def buscar_orcamentos_setor(setor_id: int, ano: int) -> list[dict]:
    """
    Retorna os 12 meses do ano para o setor informado, incluindo valor orçado
    e total gasto real para comparação. Meses sem registro retornam valor=0.
    Usa intervalo SARGable de datas para aproveitar idx_despesas_setor_data.
    """
    query = """
        WITH meses AS (
            SELECT generate_series(1, 12) AS mes
        ),
        gastos_mes AS (
            SELECT
                EXTRACT(MONTH FROM d.data_compra)::integer AS mes,
                COALESCE(SUM(d.valor), 0) AS gasto_real
            FROM despesas d
            WHERE d.setor_id = %s
              AND d.data_compra >= make_date(%s, 1, 1)
              AND d.data_compra <= make_date(%s, 12, 31)
            GROUP BY EXTRACT(MONTH FROM d.data_compra)::integer
        )
        SELECT
            m.mes,
            COALESCE(os.valor, 0) AS valor_orcado,
            COALESCE(gm.gasto_real, 0) AS gasto_real,
            os.id AS orcamento_id
        FROM meses m
        LEFT JOIN orcamentos_setores os
            ON os.setor_id = %s AND os.ano = %s AND os.mes = m.mes
        LEFT JOIN gastos_mes gm
            ON gm.mes = m.mes
        ORDER BY m.mes ASC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (setor_id, ano, ano, setor_id, ano))
                rows = cur.fetchall()
                result = []
                for r in rows:
                    mes_num, orcado, gasto, orc_id = r
                    orcado = float(orcado or 0)
                    gasto = float(gasto or 0)
                    saldo = orcado - gasto
                    pct = round((gasto / orcado * 100), 2) if orcado > 0 else 0
                    result.append({
                        "mes": mes_num,
                        "mes_nome": MESES_PT.get(mes_num, f"Mês {mes_num}"),
                        "orcamento_id": orc_id,
                        "valor_orcado": orcado,
                        "valor_orcado_fmt": _fmt_moeda(orcado),
                        "gasto_real": gasto,
                        "gasto_real_fmt": _fmt_moeda(gasto),
                        "saldo": saldo,
                        "saldo_fmt": _fmt_moeda(saldo),
                        "percentual": pct,
                        "percentual_fmt": _fmt_percentual(pct),
                        "status": calcular_status_orcamento(pct, orcado, gasto),
                    })
                return result
    except Exception as e:
        log.error(f"Erro ao buscar orcamentos do setor {setor_id} ano {ano}: {e}")
        raise


def salvar_orcamento_setor(setor_id: int, ano: int, mes: int, valor: float) -> dict:
    """
    Insere ou atualiza (upsert) o orçamento mensal de um setor.
    Retorna o registro persistido.
    """
    valor = _validar_valor_monetario(valor, permitir_zero=True)
    if not (1 <= mes <= 12):
        raise ValueError("Mês inválido.")

    query = """
        INSERT INTO orcamentos_setores (setor_id, ano, mes, valor)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (setor_id, ano, mes) DO UPDATE SET valor = EXCLUDED.valor
        RETURNING id, setor_id, ano, mes, valor;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (setor_id, ano, mes, valor))
                r = cur.fetchone()
                conn.commit()
                return {
                    "id": r[0],
                    "setor_id": r[1],
                    "ano": r[2],
                    "mes": r[3],
                    "valor": float(r[4]),
                    "valor_fmt": _fmt_moeda(float(r[4])),
                }
    except Exception as e:
        log.error(f"Erro ao salvar orcamento do setor {setor_id}: {e}")
        raise


def salvar_orcamento_setor_todos(setor_id: int, ano: int, valor: float) -> list[dict]:
    """
    Define o mesmo valor de orçamento para todos os 12 meses do ano para o setor informado.
    Realiza upsert atômico para os meses de 1 a 12.
    """
    valor = _validar_valor_monetario(valor, permitir_zero=True)

    query = """
        INSERT INTO orcamentos_setores (setor_id, ano, mes, valor)
        SELECT %s, %s, m, %s
        FROM generate_series(1, 12) AS m
        ON CONFLICT (setor_id, ano, mes) DO UPDATE SET valor = EXCLUDED.valor
        RETURNING id, setor_id, ano, mes, valor;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (setor_id, ano, valor))
                rows = cur.fetchall()
                conn.commit()
                return [
                    {
                        "id": r[0],
                        "setor_id": r[1],
                        "ano": r[2],
                        "mes": r[3],
                        "valor": float(r[4]),
                        "valor_fmt": _fmt_moeda(float(r[4])),
                    }
                    for r in rows
                ]
    except Exception as e:
        log.error(f"Erro ao salvar orcamento para todos os meses do setor {setor_id}: {e}")
        raise


def buscar_resumo_orcamentos_setores(ano: int) -> list[dict]:
    """
    Retorna resumo anual de orçamento × gasto real para todos os setores habilitados para compras.
    Usa CTEs pré-agregadas para evitar produto cartesiano entre orcamentos_setores e despesas.
    """
    _garantir_coluna_setor_destino()
    query = """
        WITH orc_ano AS (
            SELECT setor_id, COALESCE(SUM(valor), 0) AS total_orcado
            FROM orcamentos_setores
            WHERE ano = %s
            GROUP BY setor_id
        ),
        desp_ano AS (
            SELECT setor_id, COALESCE(SUM(valor), 0) AS total_gasto
            FROM despesas
            WHERE data_compra >= make_date(%s, 1, 1)
              AND data_compra <= make_date(%s, 12, 31)
            GROUP BY setor_id
        )
        SELECT
            s.id AS setor_id,
            s.nome AS setor_nome,
            COALESCE(o.total_orcado, 0) AS total_orcado,
            COALESCE(d.total_gasto, 0) AS total_gasto
        FROM setores s
        LEFT JOIN orc_ano o ON o.setor_id = s.id
        LEFT JOIN desp_ano d ON d.setor_id = s.id
        WHERE COALESCE(s.realiza_compras, true) = true
           OR COALESCE(o.total_orcado, 0) > 0
           OR COALESCE(d.total_gasto, 0) > 0
        ORDER BY s.nome ASC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (ano, ano, ano))
                rows = cur.fetchall()
                result = []
                for r in rows:
                    s_id, s_nome, orcado, gasto = r
                    orcado = float(orcado or 0)
                    gasto = float(gasto or 0)
                    saldo = orcado - gasto
                    pct = round((gasto / orcado * 100), 2) if orcado > 0 else 0
                    result.append({
                        "setor_id": s_id,
                        "setor_nome": s_nome,
                        "total_orcado": orcado,
                        "total_orcado_fmt": _fmt_moeda(orcado),
                        "total_gasto": gasto,
                        "total_gasto_fmt": _fmt_moeda(gasto),
                        "saldo": saldo,
                        "saldo_fmt": _fmt_moeda(saldo),
                        "percentual": pct,
                        "percentual_fmt": _fmt_percentual(pct),
                        "status": calcular_status_orcamento(pct, orcado, gasto),
                    })
                return result
    except Exception as e:
        log.error(f"Erro ao buscar resumo de orcamentos por setor: {e}")
        raise


# ── Consulta Resumida por Intervalo de Datas ─────────────────────────────────

def buscar_dados_periodo(data_inicio: str, data_fim: str, setor_id: int = None, setor_destino_id: int = None, fornecedor_id: int = None, categoria_id: int = None) -> list[dict]:
    """
    Calcula os orçamentos e gastos mês a mês dentro do intervalo [data_inicio, data_fim],
    com suporte a filtros por setor responsável, setor de destino, fornecedor e categoria, usando CTEs pré-agregadas.
    """
    _garantir_coluna_setor_destino()
    query = """
        WITH meses_periodo AS (
            SELECT generate_series(
                date_trunc('month', %s::date),
                date_trunc('month', %s::date),
                interval '1 month'
            )::date AS inicio_mes
        ),
        orcamento_por_mes AS (
            SELECT
                os.ano,
                os.mes,
                COALESCE(SUM(os.valor), 0) AS valor_orcado
            FROM orcamentos_setores os
            WHERE (%s::integer IS NULL OR os.setor_id = %s::integer)
            GROUP BY os.ano, os.mes
        ),
        gasto_por_mes AS (
            SELECT
                date_trunc('month', d.data_compra)::date AS inicio_mes,
                COALESCE(SUM(d.valor), 0) AS gasto_mensal
            FROM despesas d
            WHERE d.data_compra >= %s::date
              AND d.data_compra <= %s::date
              AND (%s::integer IS NULL OR d.setor_id = %s::integer)
              AND (%s::integer IS NULL OR COALESCE(d.setor_destino_id, d.setor_id) = %s::integer)
              AND (%s::integer IS NULL OR d.fornecedor_id = %s::integer)
              AND (%s::integer IS NULL OR d.rubrica_id = %s::integer)
            GROUP BY date_trunc('month', d.data_compra)::date
        ),
        alerta_por_ano AS (
            SELECT ano, MAX(percentual_alerta) AS percentual_alerta
            FROM orcamentos_anuais
            GROUP BY ano
        )
        SELECT
            EXTRACT(YEAR FROM m.inicio_mes)::integer AS ano,
            EXTRACT(MONTH FROM m.inicio_mes)::integer AS mes,
            COALESCE(oc.valor_orcado, 0) AS orcado_mensal,
            COALESCE(gm.gasto_mensal, 0) AS gasto_mensal,
            COALESCE(ROUND((COALESCE(gm.gasto_mensal, 0) / NULLIF(COALESCE(oc.valor_orcado, 0), 0)) * 100, 2), 0) AS percentual_utilizado,
            CASE
                WHEN COALESCE(oc.valor_orcado, 0) = 0 AND COALESCE(gm.gasto_mensal, 0) > 0 THEN 'Acima do orçamento'
                WHEN (COALESCE(gm.gasto_mensal, 0) / NULLIF(COALESCE(oc.valor_orcado, 0), 0)) * 100 >= 100 THEN 'Acima do orçamento'
                WHEN (COALESCE(gm.gasto_mensal, 0) / NULLIF(COALESCE(oc.valor_orcado, 0), 0)) * 100 >= 80 THEN 'Perto do orçamento'
                ELSE 'Dentro do orçamento'
            END AS status,
            COALESCE(oa.percentual_alerta, 80) AS pct_alerta
        FROM meses_periodo m
        LEFT JOIN orcamento_por_mes oc
            ON oc.ano = EXTRACT(YEAR FROM m.inicio_mes)::integer
           AND oc.mes = EXTRACT(MONTH FROM m.inicio_mes)::integer
        LEFT JOIN gasto_por_mes gm
            ON gm.inicio_mes = m.inicio_mes
        LEFT JOIN alerta_por_ano oa
            ON oa.ano = EXTRACT(YEAR FROM m.inicio_mes)::integer
        ORDER BY m.inicio_mes ASC;
    """

    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                _configurar_timeout_relatorio(cur)
                cur.execute(query, (
                    data_inicio, data_fim,
                    setor_id, setor_id,
                    data_inicio, data_fim,
                    setor_id, setor_id,
                    setor_destino_id, setor_destino_id,
                    fornecedor_id, fornecedor_id,
                    categoria_id, categoria_id
                ))
                rows = cur.fetchall()
    except Exception as e:
        log.error(f"Erro ao buscar dados consolidados: {e}")
        raise

    meses = []
    for r in rows:
        ano_num, mes_num, orcado, gasto, pct, status_sql, pct_alerta = r
        orcado = float(orcado or 0)
        gasto = float(gasto or 0)
        pct = float(pct or 0)
        nome_mes = MESES_PT.get(mes_num, f"Mês {mes_num}")

        meses.append({
            "ano": ano_num,
            "mes_num": mes_num,
            "mes": f"{nome_mes}/{ano_num}",
            "mes_puro": nome_mes,
            "orcado": orcado,
            "orcado_fmt": _fmt_moeda(orcado),
            "gasto": gasto,
            "gasto_fmt": _fmt_moeda(gasto),
            "saldo": orcado - gasto,
            "saldo_fmt": _fmt_moeda(orcado - gasto),
            "percentual": round(pct, 2),
            "percentual_fmt": _fmt_percentual(pct),
            "status": calcular_status_orcamento(pct, orcado, gasto),
            "pct_alerta": float(pct_alerta or 80),
        })

    return meses


def buscar_dados(ano: int = None, mes: int = None) -> list[list[str]]:
    """Função legada para compatibilidade com main.py CLI."""
    filtro_ano = int(ano or config.ANO_FILTRO)
    if mes and 1 <= int(mes) <= 12:
        mes_int = int(mes)
        ultimo_dia = calendar.monthrange(filtro_ano, mes_int)[1]
        dt_inicio = f"{filtro_ano}-{mes_int:02d}-01"
        dt_fim = f"{filtro_ano}-{mes_int:02d}-{ultimo_dia:02d}"
    else:
        dt_inicio = f"{filtro_ano}-01-01"
        dt_fim = f"{filtro_ano}-12-31"

    registros = buscar_dados_periodo(dt_inicio, dt_fim)
    dados = []
    for m in registros:
        dados.append([
            m["mes_puro"],
            m["orcado_fmt"],
            m["gasto_fmt"],
            m["percentual_fmt"],
            m["status"]
        ])
    return dados


# ── Consulta Detalhada por Intervalo de Datas ────────────────────────────────

def buscar_despesas_periodo(data_inicio: str, data_fim: str, setor_id: int = None, setor_destino_id: int = None, fornecedor_id: int = None, categoria_id: int = None) -> list[dict]:
    """
    Retorna despesas detalhadas no período contemplando Setor Responsável, Setor de Destino, Fornecedor, Categoria e Destino.
    """
    _garantir_coluna_setor_destino()
    query = """
        SELECT d.id,
               d.descricao,
               d.valor,
               TO_CHAR(d.data_compra, 'DD/MM/YYYY') AS data_formatada,
               d.data_compra,
               COALESCE(s.nome, 'Sem Setor') AS setor,
               COALESCE(sd.nome, s.nome, 'Sem Setor') AS setor_destino,
               COALESCE(f.nome, 'Sem Fornecedor') AS fornecedor,
               COALESCE(r.nome, 'Sem Categoria') AS categoria,
               COALESCE(d.destino, 'Geral') AS destino,
               EXTRACT(MONTH FROM d.data_compra)::integer AS mes,
               EXTRACT(YEAR FROM d.data_compra)::integer AS ano_compra,
               d.setor_id,
               COALESCE(d.setor_destino_id, d.setor_id) AS setor_destino_id,
               d.fornecedor_id,
               d.rubrica_id AS categoria_id
        FROM despesas d
        LEFT JOIN setores s ON s.id = d.setor_id
        LEFT JOIN setores sd ON sd.id = d.setor_destino_id
        LEFT JOIN fornecedores f ON f.id = d.fornecedor_id
        LEFT JOIN rubricas r ON r.id = d.rubrica_id
        WHERE d.data_compra >= %s AND d.data_compra <= %s
          AND (%s IS NULL OR d.setor_id = %s)
          AND (%s IS NULL OR COALESCE(d.setor_destino_id, d.setor_id) = %s)
          AND (%s IS NULL OR d.fornecedor_id = %s)
          AND (%s IS NULL OR d.rubrica_id = %s)
         ORDER BY d.data_compra DESC, d.id DESC
         LIMIT %s;
    """

    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                _configurar_timeout_relatorio(cur)
                cur.execute(query, (
                    data_inicio, data_fim,
                    setor_id, setor_id,
                    setor_destino_id, setor_destino_id,
                    fornecedor_id, fornecedor_id,
                    categoria_id, categoria_id,
                    MAX_DESPESAS_POR_CONSULTA + 1,
                ))
                rows = cur.fetchall()
    except Exception as e:
        log.error(f"Erro ao buscar despesas do período: {e}")
        raise

    despesas = []
    for row in rows:
        d_id, desc, val, dt_fmt, dt_raw, setor, setor_destino, fornecedor, categoria, destino, m_num, ano_c, s_id, sd_id, f_id, c_id = row
        val_float = float(val or 0)
        m_nome = MESES_PT.get(m_num, f"Mês {m_num}" if m_num else "-")

        despesas.append({
            "id": d_id,
            "descricao": desc,
            "valor": val_float,
            "valor_fmt": _fmt_moeda(val_float),
            "data": dt_fmt or (dt_raw.strftime("%d/%m/%Y") if dt_raw else ""),
            "data_raw": dt_raw.strftime("%Y-%m-%d") if dt_raw else "",
            "setor": setor,
            "setor_id": s_id,
            "setor_destino": setor_destino,
            "setor_destino_id": sd_id,
            "fornecedor": fornecedor,
            "fornecedor_id": f_id,
            "categoria": categoria,
            "categoria_id": c_id,
            "destino": destino,
            "mes_num": m_num,
            "mes_nome": f"{m_nome}/{ano_c}" if ano_c else m_nome,
        })

    return despesas


def buscar_despesas(ano: int = None, mes: int = None) -> list[dict]:
    """Alias legado."""
    filtro_ano = int(ano or config.ANO_FILTRO)
    if mes and 1 <= int(mes) <= 12:
        mes_int = int(mes)
        ultimo_dia = calendar.monthrange(filtro_ano, mes_int)[1]
        dt_inicio = f"{filtro_ano}-{mes_int:02d}-01"
        dt_fim = f"{filtro_ano}-{mes_int:02d}-{ultimo_dia:02d}"
    else:
        dt_inicio = f"{filtro_ano}-01-01"
        dt_fim = f"{filtro_ano}-12-31"
    return buscar_despesas_periodo(dt_inicio, dt_fim)


def buscar_periodo_despesas() -> dict:
    """Retorna a data da primeira e da última despesa cadastrada (formato ISO YYYY-MM-DD)."""
    query = """
        SELECT MIN(data_compra), MAX(data_compra)
        FROM despesas
        WHERE data_compra IS NOT NULL;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                row = cur.fetchone()
    except Exception as e:
        log.error(f"Erro ao buscar período das despesas: {e}")
        raise

    def _fmt_iso(val):
        if val is None:
            return None
        if hasattr(val, "strftime"):
            return val.strftime("%Y-%m-%d")
        return str(val)

    data_inicio = _fmt_iso(row[0]) if row else None
    data_fim = _fmt_iso(row[1]) if row else None
    return {
        "data_inicio": data_inicio,
        "data_fim": data_fim,
        "possui_despesas": bool(data_inicio and data_fim),
    }


def _obter_ou_criar_orcamento_mensal_id(cur, ano: int, mes: int) -> int:
    """Obtém ou cria o orcamento_mensal_id para (ano, mes) de forma otimizada."""
    cur.execute(
        """
        SELECT om.id, oa.id
        FROM orcamentos_anuais oa
        LEFT JOIN orcamentos_mensais om
               ON om.orcamento_anual_id = oa.id AND om.mes = %s
        WHERE oa.ano = %s
        ORDER BY oa.id ASC
        LIMIT 1;
        """,
        (mes, ano),
    )
    row = cur.fetchone()
    if row and row[0] is not None:
        return row[0]

    if row and row[1] is not None:
        oa_id = row[1]
    else:
        cur.execute(
            "INSERT INTO orcamentos_anuais (ano, valor_orcado, percentual_alerta, descricao) "
            "VALUES (%s, 0, 80, %s) RETURNING id;",
            (ano, f"Orçamento {ano}"),
        )
        oa_id = cur.fetchone()[0]

    cur.execute(
        """
        INSERT INTO orcamentos_mensais (orcamento_anual_id, mes, valor)
        VALUES (%s, %s, 0)
        ON CONFLICT (orcamento_anual_id, mes) DO UPDATE SET valor = orcamentos_mensais.valor
        RETURNING id;
        """,
        (oa_id, mes),
    )
    return cur.fetchone()[0]


# ── Cadastro, Exclusão e Limpeza de Despesas ─────────────────────────────────

def cadastrar_despesa(descricao: str, valor: float, data_compra: str, setor_id: int, fornecedor_id: int, categoria_id: int, destino: str = "", setor_destino_id: int | None = None) -> dict:
    """
    Cadastra uma nova despesa empresarial contemplando:
    Setor Responsável, Setor de Destino, Fornecedor, Categoria, Destino, Descrição, Valor e Data.
    """
    _garantir_coluna_setor_destino()
    descricao = (descricao or "").strip()
    destino_raw = (destino or "").strip()
    if len(destino_raw) > 500:
        raise ValueError("O campo Destino / Finalidade deve ter no máximo 500 caracteres.")
    destino = destino_raw or "Sede / Uso Geral"

    if not descricao:
        raise ValueError("A descrição da despesa é obrigatória.")
    valor = _validar_valor_monetario(valor, permitir_zero=False)
    if not data_compra:
        raise ValueError("A data da compra é obrigatória.")
    if not setor_id:
        raise ValueError("O setor responsável é obrigatório.")
    if not setor_destino_id:
        setor_destino_id = setor_id
    if not fornecedor_id:
        raise ValueError("O fornecedor é obrigatório.")
    if not categoria_id:
        raise ValueError("A categoria é obrigatória.")

    dt = datetime.strptime(data_compra, "%Y-%m-%d").date()
    ano = dt.year
    mes = dt.month

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(realiza_compras, true) FROM setores WHERE id = %s;", (setor_id,))
            row_setor = cur.fetchone()
            if not row_setor:
                raise ValueError("Setor responsável não encontrado.")
            if not row_setor[0]:
                raise ValueError("O setor selecionado não está habilitado para realizar compras.")

            om_id = _obter_ou_criar_orcamento_mensal_id(cur, ano, mes)

            cur.execute(
                """
                INSERT INTO despesas (descricao, valor, data_compra, setor_id, setor_destino_id, fornecedor_id, rubrica_id, destino, orcamento_mensal_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, descricao, valor, data_compra, setor_id, setor_destino_id, fornecedor_id, rubrica_id, destino;
                """,
                (descricao, valor, dt, setor_id, setor_destino_id, fornecedor_id, categoria_id, destino, om_id)
            )
            row = cur.fetchone()
            conn.commit()

            return {
                "id": row[0],
                "descricao": row[1],
                "valor": float(row[2]),
                "data_compra": row[3].strftime("%Y-%m-%d"),
                "setor_id": row[4],
                "setor_destino_id": row[5],
                "fornecedor_id": row[6],
                "categoria_id": row[7],
                "destino": row[8],
                "orcamento_mensal_id": om_id,
            }


def atualizar_despesa(despesa_id: int, descricao: str, valor: float, data_compra: str, setor_id: int, fornecedor_id: int, categoria_id: int, destino: str = "", setor_destino_id: int | None = None) -> dict:
    """
    Atualiza um lançamento de despesa existente.
    """
    _garantir_coluna_setor_destino()
    descricao = (descricao or "").strip()
    destino_raw = (destino or "").strip()
    if len(destino_raw) > 500:
        raise ValueError("O campo Destino / Finalidade deve ter no máximo 500 caracteres.")
    destino = destino_raw or "Sede / Uso Geral"

    if not despesa_id:
        raise ValueError("ID da despesa inválido.")
    if not descricao:
        raise ValueError("A descrição da despesa é obrigatória.")
    valor = _validar_valor_monetario(valor, permitir_zero=False)
    if not data_compra:
        raise ValueError("A data da compra é obrigatória.")
    if not setor_id:
        raise ValueError("O setor responsável é obrigatório.")
    if not setor_destino_id:
        setor_destino_id = setor_id
    if not fornecedor_id:
        raise ValueError("O fornecedor é obrigatório.")
    if not categoria_id:
        raise ValueError("A categoria é obrigatória.")

    dt = datetime.strptime(data_compra, "%Y-%m-%d").date()
    ano = dt.year
    mes = dt.month

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(realiza_compras, true) FROM setores WHERE id = %s;", (setor_id,))
            row_setor = cur.fetchone()
            if not row_setor:
                raise ValueError("Setor responsável não encontrado.")
            if not row_setor[0]:
                raise ValueError("O setor selecionado não está habilitado para realizar compras.")

            om_id = _obter_ou_criar_orcamento_mensal_id(cur, ano, mes)

            cur.execute(
                """
                UPDATE despesas
                SET descricao = %s,
                    valor = %s,
                    data_compra = %s,
                    setor_id = %s,
                    setor_destino_id = %s,
                    fornecedor_id = %s,
                    rubrica_id = %s,
                    destino = %s,
                    orcamento_mensal_id = %s
                WHERE id = %s
                RETURNING id, descricao, valor, data_compra, setor_id, setor_destino_id, fornecedor_id, rubrica_id, destino;
                """,
                (descricao, valor, dt, setor_id, setor_destino_id, fornecedor_id, categoria_id, destino, om_id, despesa_id)
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("Despesa não encontrada para atualização.")
            conn.commit()

            return {
                "id": row[0],
                "descricao": row[1],
                "valor": float(row[2]),
                "data_compra": row[3].strftime("%Y-%m-%d"),
                "setor_id": row[4],
                "setor_destino_id": row[5],
                "fornecedor_id": row[6],
                "categoria_id": row[7],
                "destino": row[8],
                "orcamento_mensal_id": om_id,
            }


def excluir_despesa(despesa_id: int) -> dict:
    """Exclui uma única despesa pelo ID."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM despesas WHERE id = %s RETURNING id, descricao, valor;", (despesa_id,))
            r = cur.fetchone()
            if not r:
                raise ValueError("Despesa não encontrada.")
            conn.commit()
            return {"id": r[0], "descricao": r[1], "valor": float(r[2])}


def limpar_todas_despesas() -> int:
    """Remove todas as despesas cadastradas no sistema em uma única operação. Retorna a quantidade apagada."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM despesas;")
            total = cur.rowcount or 0
            conn.commit()
            return total


# ── Autenticação e Permissões de Usuários ────────────────────────────────────

# Catálogo de permissões granulares para usuários do tipo 'usuario'
# Administradores ('admin') possuem automaticamente todas as permissões = True.
PERMISSOES_PADRAO_USUARIO: dict[str, bool] = {
    "despesas_criar": True,
    "despesas_editar": True,
    "despesas_excluir": False,
    "setores_gerenciar": False,
    "fornecedores_gerenciar": False,
    "categorias_gerenciar": False,
    "orcamentos_editar": False,
    "relatorios_exportar": True,
}

_schema_permissoes_ok = False
_schema_permissoes_lock = threading.Lock()

_schema_setor_destino_ok = False
_schema_setor_destino_lock = threading.Lock()


def _verificar_schema_em_leitura(consultas: tuple[str, ...]) -> None:
    """Confirma schema e acesso de leitura sem executar DDL pela role do runtime."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                for consulta in consultas:
                    cur.execute(consulta)
    except Exception as e:
        raise RuntimeError(
            "O schema obrigatório do BudgetControl está ausente ou a role de runtime não tem leitura. "
            "Execute DB scripts/migration_runtime_least_privilege.sql como administrador e confira os grants."
        ) from e


def _garantir_coluna_setor_destino() -> None:
    """Verifica em modo somente leitura as colunas usadas por despesas e setores."""
    global _schema_setor_destino_ok
    if _schema_setor_destino_ok:
        return
    with _schema_setor_destino_lock:
        if _schema_setor_destino_ok:
            return
        _verificar_schema_em_leitura((
            "SELECT setor_destino_id, destino FROM public.despesas LIMIT 0;",
            "SELECT realiza_compras FROM public.setores LIMIT 0;",
        ))
        _schema_setor_destino_ok = True


def normalizar_permissoes(permissoes_raw: dict | str | None, tipo: str = "usuario") -> dict[str, bool]:
    """
    Normaliza o dicionário de permissões garantindo todas as chaves conhecidas.
    Para perfil 'admin', todas as permissões são sempre True.
    """
    if (tipo or "").strip().lower() == "admin":
        return {k: True for k in PERMISSOES_PADRAO_USUARIO}

    parsed: dict = {}
    if isinstance(permissoes_raw, str) and permissoes_raw.strip():
        try:
            obj = json.loads(permissoes_raw)
            if isinstance(obj, dict):
                parsed = obj
        except Exception:
            parsed = {}
    elif isinstance(permissoes_raw, dict):
        parsed = permissoes_raw

    resultado: dict[str, bool] = {}
    for chave, valor_padrao in PERMISSOES_PADRAO_USUARIO.items():
        if chave in parsed:
            valor = parsed[chave]
            resultado[chave] = valor if type(valor) is bool else bool(valor_padrao)
        else:
            resultado[chave] = bool(valor_padrao)
    return resultado


def validar_permissoes_entrada(permissoes: dict) -> None:
    """Rejeita permissões desconhecidas e valores que não sejam booleanos JSON."""
    if not isinstance(permissoes, dict):
        raise ValueError("Formato de permissões inválido.")
    desconhecidas = set(permissoes) - set(PERMISSOES_PADRAO_USUARIO)
    if desconhecidas:
        raise ValueError("A solicitação contém permissões desconhecidas.")
    if any(type(valor) is not bool for valor in permissoes.values()):
        raise ValueError("Cada permissão deve ser true ou false.")


_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_E164_REGEX = re.compile(r"^\+\d{10,15}$")


def _validar_email(email_raw: str | None, obrigatorio: bool = True) -> str:
    """Valida e normaliza um endereço de e-mail."""
    email = (email_raw or "").strip().lower()
    if not email:
        if obrigatorio:
            raise ValueError("O endereço de e-mail é obrigatório.")
        return ""
    if len(email) > 255 or not _EMAIL_REGEX.match(email):
        raise ValueError("Informe um endereço de e-mail válido (ex: nome@empresa.com).")
    return email


def _validar_telefone(telefone_raw: str | None, obrigatorio: bool = False) -> str:
    """Valida e normaliza telefone para formato E.164 (assume +55 para números brasileiros de 10-11 dígitos)."""
    bruto = (telefone_raw or "").strip()
    if not bruto:
        if obrigatorio:
            raise ValueError("Informe um número de telefone válido.")
        return ""
    tem_mais = bruto.startswith("+")
    digitos = re.sub(r"\D", "", bruto)
    if not digitos:
        raise ValueError("Informe um número de telefone válido com DDD.")
    if tem_mais:
        normalizado = f"+{digitos}"
    elif len(digitos) in (10, 11):
        normalizado = f"+55{digitos}"
    elif 12 <= len(digitos) <= 15 and digitos.startswith("55"):
        normalizado = f"+{digitos}"
    else:
        raise ValueError("Informe um telefone válido com DDD (ex: (11) 99999-9999 ou +5511999999999).")
    if not _E164_REGEX.match(normalizado):
        raise ValueError("Número de telefone fora do padrão internacional (+DDI DDD Número).")
    return normalizado


def _garantir_coluna_permissoes() -> None:
    """Verifica as colunas de conta, OTP e rate limit sem alterar o schema."""
    global _schema_permissoes_ok
    if _schema_permissoes_ok:
        return
    with _schema_permissoes_lock:
        if _schema_permissoes_ok:
            return
        _verificar_schema_em_leitura((
            "SELECT permissoes, email, session_version, telefone, email_confirmado, supabase_auth_id FROM public.usuarios LIMIT 0;",
            "SELECT id, usuario_id, token_hash, expira_em, usado_em, ip_solicitante, criado_em FROM public.tokens_recuperacao_senha LIMIT 0;",
            "SELECT id, challenge_hash, usuario_id, tipo, email_destino, otp_dev_hash, tentativas, max_tentativas, expira_em, verificado_em, reset_token_hash, reset_expira_em, usado_em, ip_solicitante, criado_em FROM public.verificacoes_conta_otp LIMIT 0;",
            "SELECT chave, contagem, expira_em, bloqueado_ate, atualizado_em FROM public.rate_limits LIMIT 0;",
        ))
        _schema_permissoes_ok = True


def buscar_usuario_por_username(username: str) -> dict | None:
    """
    Retorna o dict do usuário pelo username (case-insensitive), ou None se não encontrado / inativo.
    Popula imediatamente o _user_cache por ID para evitar nova consulta no redirect pós-login.
    """
    username = (username or "").strip()
    if not username:
        return None
    _garantir_coluna_permissoes()
    query = """
        SELECT id, username, senha_hash, nome_completo, tipo, ativo,
               COALESCE(permissoes, '{}'::jsonb), COALESCE(email, ''),
               COALESCE(session_version, 1), COALESCE(telefone, ''),
               COALESCE(email_confirmado, true), COALESCE(supabase_auth_id, '')
        FROM usuarios
        WHERE ativo = true
          AND (
              LOWER(username) = LOWER(%s)
              OR (email IS NOT NULL AND email <> '' AND LOWER(email) = LOWER(%s))
          )
        ORDER BY CASE WHEN LOWER(username) = LOWER(%s) THEN 0 ELSE 1 END
        LIMIT 1;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (username, username, username))
                row = cur.fetchone()
                if not row:
                    return None
                tipo = row[4]
                dados = {
                    "id": row[0],
                    "username": row[1],
                    "senha_hash": row[2],
                    "nome_completo": row[3],
                    "tipo": tipo,
                    "ativo": row[5],
                    "permissoes": normalizar_permissoes(row[6], tipo),
                    "email": row[7] or "",
                    "session_version": int(row[8] or 1),
                    "telefone": row[9] or "",
                    "email_confirmado": bool(row[10]),
                    "supabase_auth_id": row[11] or "",
                }
                if _USER_CACHE_TTL > 0:
                    with _user_cache_lock:
                        _user_cache[int(row[0])] = (time.monotonic(), dados)
                copia = dict(dados)
                copia["permissoes"] = dict(dados["permissoes"])
                return copia
    except Exception as e:
        log.error(f"Erro ao buscar usuário '{username}': {e}")
        return None


def buscar_usuario_por_username_por_id(user_id: int) -> dict | None:
    """
    Retorna o dict do usuário pelo ID (usado pelo user_loader do flask-login).
    Por padrão consulta o banco diretamente (_USER_CACHE_TTL=0) para garantir revogação imediata
    entre múltiplos workers do Gunicorn; se USER_CACHE_TTL > 0, usa cache em memória com TTL.
    """
    uid = int(user_id)
    _garantir_coluna_permissoes()
    if _USER_CACHE_TTL > 0:
        agora = time.monotonic()
        with _user_cache_lock:
            cached = _user_cache.get(uid)
            if cached and (agora - cached[0]) < _USER_CACHE_TTL:
                copia = dict(cached[1])
                copia["permissoes"] = dict(cached[1].get("permissoes", {}))
                return copia

    query = """
        SELECT id, username, senha_hash, nome_completo, tipo, ativo,
               COALESCE(permissoes, '{}'::jsonb), COALESCE(email, ''),
               COALESCE(session_version, 1), COALESCE(telefone, ''),
               COALESCE(email_confirmado, true), COALESCE(supabase_auth_id, '')
        FROM usuarios
        WHERE id = %s AND ativo = true
        LIMIT 1;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (uid,))
                row = cur.fetchone()
                if not row:
                    invalidar_cache_usuario(uid)
                    return None
                tipo = row[4]
                dados = {
                    "id": row[0],
                    "username": row[1],
                    "senha_hash": row[2],
                    "nome_completo": row[3],
                    "tipo": tipo,
                    "ativo": row[5],
                    "permissoes": normalizar_permissoes(row[6], tipo),
                    "email": row[7] or "",
                    "session_version": int(row[8] or 1),
                    "telefone": row[9] or "",
                    "email_confirmado": bool(row[10]),
                    "supabase_auth_id": row[11] or "",
                }
                if _USER_CACHE_TTL > 0:
                    with _user_cache_lock:
                        _user_cache[uid] = (time.monotonic(), dados)
                copia = dict(dados)
                copia["permissoes"] = dict(dados["permissoes"])
                return copia
    except Exception as e:
        log.error(f"Erro ao buscar usuário ID={user_id}: {e}")
        return None


def revogar_sessoes_usuario(user_id: int) -> int:
    """Incrementa a versão de sessão e invalida todas as sessões atuais do usuário."""
    _garantir_coluna_permissoes()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                   SET session_version = COALESCE(session_version, 1) + 1
                 WHERE id = %s
             RETURNING session_version;
                """,
                (int(user_id),),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("Usuário não encontrado.")
    invalidar_cache_usuario(int(user_id))
    return int(row[0])


def verificar_senha(senha_plain: str, senha_hash: str) -> bool:
    """Verifica se a senha em texto plano corresponde ao hash bcrypt armazenado."""
    try:
        return bcrypt.checkpw(senha_plain.encode("utf-8"), senha_hash.encode("utf-8"))
    except Exception as e:
        log.error(f"Erro ao verificar senha: {e}")
        return False


def verificar_senha_dummy(senha_plain: str) -> None:
    """Executa bcrypt.checkpw contra um hash constante para evitar enumeração por Timing Attack."""
    try:
        bcrypt.checkpw((senha_plain or "").encode("utf-8"), _DUMMY_BCRYPT_HASH.encode("utf-8"))
    except Exception:
        pass


def _hash_senha(nova_senha: str, username: str = "", nome_completo: str = "") -> str:
    """
    Gera hash bcrypt (cost 12) após validar complexidade da senha.

    Args:
        nova_senha: Senha em texto plano a ser validada e hasheada
        username: (Opcional) Nome de usuário para validação extra
        nome_completo: (Opcional) Nome completo para validação extra

    Raises:
        ValueError: Se a senha não atender aos critérios de complexidade
    """
    # Validação retrocompatível de comprimento mínimo (nunca rejeitar senhas legais existentes)
    if len(nova_senha) < 8:
        raise ValueError("A nova senha deve ter pelo menos 8 caracteres.")

    # Validação de complexidade (10+ caracteres, números, especiais obrigatórios)
    valida, msg_erro = password_validation.validar_senha_segura(nova_senha, username, nome_completo)
    if not valida:
        raise ValueError(msg_erro)

    return bcrypt.hashpw(nova_senha.encode("utf-8"), bcrypt.gensalt(12)).decode("utf-8")


def atualizar_ultimo_acesso(user_id: int) -> None:
    """Registra o timestamp do último acesso bem-sucedido do usuário."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE usuarios SET ultimo_acesso = now() WHERE id = %s;",
                    (user_id,)
                )
    except Exception as e:
        log.error(f"Erro ao atualizar último acesso (user_id={user_id}): {e}")


def atualizar_ultimo_acesso_async(user_id: int) -> None:
    """Atualiza ultimo_acesso em thread de segundo plano para não bloquear o tempo de resposta do login."""
    threading.Thread(
        target=atualizar_ultimo_acesso,
        args=(int(user_id),),
        daemon=True,
        name=f"last-access-{user_id}",
    ).start()


def trocar_senha(user_id: int, nova_senha: str) -> None:
    """Gera novo hash bcrypt, atualiza a senha do usuário no banco e invalida tokens/desafios OTP pendentes."""
    _garantir_coluna_permissoes()
    novo_hash = _hash_senha(nova_senha)
    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE usuarios SET senha_hash = %s, session_version = COALESCE(session_version, 1) + 1 WHERE id = %s RETURNING id, session_version;",
                    (novo_hash, user_id),
                )
                atualizado = cur.fetchone()
                if not atualizado:
                    raise RuntimeError(
                        f"Falha ao persistir nova senha em public.usuarios (user_id={user_id}: 0 linhas atualizadas)."
                    )
                cur.execute(
                    "UPDATE tokens_recuperacao_senha SET usado_em = now() WHERE usuario_id = %s AND usado_em IS NULL;",
                    (user_id,),
                )
                cur.execute(
                    "UPDATE verificacoes_conta_otp SET usado_em = now() WHERE usuario_id = %s AND tipo = 'reset_senha' AND usado_em IS NULL;",
                    (user_id,),
                )
        invalidar_cache_usuario(user_id)
        log.info(
            f"Nova senha persistida em public.usuarios para user_id={user_id} (session_version={atualizado[1]})."
        )
    except Exception as e:
        log.error(f"Erro ao trocar senha (user_id={user_id}): {e}")
        raise


def redefinir_senha_por_username(username: str, nova_senha: str) -> dict:
    """
    Redefine a senha sem exigir a senha atual (recuperação via CLI).
    Reativa a conta se estiver inativa e invalida tokens/desafios pendentes. Não registra a senha em log.
    """
    _garantir_coluna_permissoes()
    username = (username or "").strip()
    if not username:
        raise ValueError("Informe o nome de usuário.")
    novo_hash = _hash_senha(nova_senha)
    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE usuarios
                       SET senha_hash = %s,
                           ativo = true,
                           session_version = COALESCE(session_version, 1) + 1
                     WHERE LOWER(username) = LOWER(%s)
                        OR (email IS NOT NULL AND email <> '' AND LOWER(email) = LOWER(%s))
                 RETURNING id, username, tipo, session_version;
                    """,
                    (novo_hash, username, username),
                )
                row = cur.fetchone()
                if not row:
                    raise ValueError(f"Usuário '{username}' não encontrado.")
                cur.execute(
                    "UPDATE tokens_recuperacao_senha SET usado_em = now() WHERE usuario_id = %s AND usado_em IS NULL;",
                    (row[0],),
                )
                cur.execute(
                    "UPDATE verificacoes_conta_otp SET usado_em = now() WHERE usuario_id = %s AND tipo = 'reset_senha' AND usado_em IS NULL;",
                    (row[0],),
                )
        invalidar_cache_usuario(row[0])
        log.info(
            f"Nova senha persistida em public.usuarios via CLI para '{row[1]}' (user_id={row[0]}, session_version={row[3]})."
        )
        return {"id": row[0], "username": row[1], "tipo": row[2], "session_version": int(row[3])}
    except ValueError:
        raise
    except Exception as e:
        log.error(f"Erro ao redefinir senha do usuário '{username}': {e}")
        raise


def buscar_usuarios() -> list[dict]:
    """Retorna a lista de usuários cadastrados (sem o hash de senha), incluindo e-mail e permissões."""
    _garantir_coluna_permissoes()
    query = """
        SELECT id, username, nome_completo, tipo, ativo, criado_em, ultimo_acesso,
               COALESCE(permissoes, '{}'::jsonb), COALESCE(email, '')
        FROM usuarios
        ORDER BY nome_completo ASC, username ASC;
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                return [
                    {
                        "id": r[0],
                        "username": r[1],
                        "nome_completo": r[2],
                        "tipo": r[3],
                        "ativo": r[4],
                        "criado_em": r[5].strftime("%d/%m/%Y %H:%M") if r[5] else "",
                        "ultimo_acesso": r[6].strftime("%d/%m/%Y %H:%M") if r[6] else "Nunca acessou",
                        "permissoes": normalizar_permissoes(r[7], r[3]),
                        "email": r[8] or "",
                    }
                    for r in rows
                ]
    except Exception as e:
        log.error(f"Erro ao buscar usuários: {e}")
        return []


def cadastrar_usuario(
    username: str,
    senha_plain: str,
    nome_completo: str,
    tipo: str = "usuario",
    permissoes: dict | None = None,
    email: str | None = None,
    email_confirmado: bool = False,
) -> dict:
    """Cadastra um novo usuário no banco com e-mail obrigatório, senha bcrypt e permissões granulares."""
    _garantir_coluna_permissoes()
    username = (username or "").strip().lower()
    nome_completo = (nome_completo or "").strip()
    tipo = (tipo or "usuario").strip().lower()
    email_norm = _validar_email(email, obrigatorio=True)

    if not username or len(username) < 3:
        raise ValueError("O login deve ter pelo menos 3 caracteres.")
    if not re.match(r"^[a-z0-9]+$", username):
        raise ValueError("O login deve conter apenas letras e números (sem símbolos ou espaços).")
    if not nome_completo:
        raise ValueError("O nome completo é obrigatório.")
    if tipo not in ("admin", "usuario"):
        raise ValueError("O perfil deve ser 'admin' ou 'usuario'.")

    if permissoes is not None:
        validar_permissoes_entrada(permissoes)
    novo_hash = _hash_senha(senha_plain)
    perms_norm = normalizar_permissoes(permissoes, tipo)

    query = """
        INSERT INTO usuarios (username, email, senha_hash, nome_completo, tipo, ativo, permissoes, email_confirmado)
        VALUES (%s, %s, %s, %s, %s, true, %s::jsonb, %s)
        RETURNING id, username, nome_completo, tipo, ativo, criado_em, COALESCE(permissoes, '{}'::jsonb), COALESCE(email, ''), COALESCE(email_confirmado, false);
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM usuarios WHERE LOWER(email) = LOWER(%s) LIMIT 1;",
                    (email_norm,),
                )
                if cur.fetchone():
                    raise ValueError(f"O e-mail '{email_norm}' já está vinculado a outro usuário.")

                cur.execute(query, (username, email_norm, novo_hash, nome_completo, tipo, json.dumps(perms_norm), bool(email_confirmado)))
                r = cur.fetchone()
                conn.commit()
                return {
                    "id": r[0],
                    "username": r[1],
                    "nome_completo": r[2],
                    "tipo": r[3],
                    "ativo": r[4],
                    "criado_em": r[5].strftime("%d/%m/%Y %H:%M") if r[5] else "",
                    "ultimo_acesso": "Nunca acessou",
                    "permissoes": normalizar_permissoes(r[6], r[3]),
                    "email": r[7] or "",
                    "email_confirmado": bool(r[8]),
                }
    except ValueError:
        raise
    except psycopg2.IntegrityError as ie:
        err_msg = str(ie).lower()
        if "email" in err_msg:
            raise ValueError(f"O e-mail '{email_norm}' já está em uso por outro usuário.")
        raise ValueError(f"O nome de usuário '{username}' já está em uso.")
    except Exception as e:
        log.error(f"Erro ao cadastrar usuário: {e}")
        raise


def atualizar_usuario(
    user_id: int,
    nome_completo: str,
    tipo: str,
    ativo: bool,
    current_user_id: int,
    permissoes: dict | None = None,
    email: str | None = None,
) -> dict:
    """Atualiza dados do usuário (nome, e-mail, perfil, status ativo/inativo e opcionalmente permissões)."""
    _garantir_coluna_permissoes()
    nome_completo = (nome_completo or "").strip()
    tipo = (tipo or "usuario").strip().lower()

    if not nome_completo:
        raise ValueError("O nome completo é obrigatório.")
    if tipo not in ("admin", "usuario"):
        raise ValueError("Perfil inválido. Escolha 'admin' ou 'usuario'.")
    if permissoes is not None:
        validar_permissoes_entrada(permissoes)

    email_norm = _validar_email(email, obrigatorio=True) if email is not None else None

    # Proteção: usuário logado não pode desativar a si mesmo nem remover seu perfil admin
    if user_id == current_user_id:
        if not ativo:
            raise ValueError("Você não pode desativar seu próprio usuário enquanto estiver conectado.")
        if tipo != "admin":
            raise ValueError("Você não pode remover seu próprio perfil de administrador.")

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT tipo, ativo, COALESCE(permissoes, '{}'::jsonb), COALESCE(email, '') FROM usuarios WHERE id = %s;",
                    (user_id,),
                )
                user_atual = cur.fetchone()
                if not user_atual:
                    raise ValueError("Usuário não encontrado.")

                email_final = email_norm if email_norm is not None else (user_atual[3] or "")
                if email_final:
                    cur.execute(
                        "SELECT 1 FROM usuarios WHERE LOWER(email) = LOWER(%s) AND id != %s LIMIT 1;",
                        (email_final, user_id),
                    )
                    if cur.fetchone():
                        raise ValueError(f"O e-mail '{email_final}' já está vinculado a outro usuário.")

                # Se estiver desativando ou rebaixando um admin, garantir que ainda haja pelo menos 1 admin ativo
                if (not ativo or tipo != "admin") and user_atual[0] == "admin" and user_atual[1]:
                    cur.execute(
                        "SELECT COUNT(*) FROM usuarios WHERE tipo = 'admin' AND ativo = true AND id != %s;",
                        (user_id,),
                    )
                    outros_admins = cur.fetchone()[0]
                    if outros_admins == 0:
                        raise ValueError(
                            "Não é possível alterar este usuário: o sistema deve possuir pelo menos um administrador ativo."
                        )

                perms_atuais_norm = normalizar_permissoes(user_atual[2], user_atual[0])
                perms_base = permissoes if permissoes is not None else user_atual[2]
                perms_norm = normalizar_permissoes(perms_base, tipo)
                permissoes_alteradas = (permissoes is not None) and (perms_norm != perms_atuais_norm)

                revogar_sessoes = (not ativo) or (tipo != user_atual[0]) or permissoes_alteradas
                cur.execute(
                    """
                    UPDATE usuarios
                    SET nome_completo = %s,
                        email = %s,
                        tipo = %s,
                        ativo = %s,
                        permissoes = %s::jsonb,
                        session_version = CASE WHEN %s THEN COALESCE(session_version, 1) + 1 ELSE COALESCE(session_version, 1) END
                    WHERE id = %s
                    RETURNING id, username, nome_completo, tipo, ativo, COALESCE(permissoes, '{}'::jsonb), COALESCE(email, '');
                    """,
                    (nome_completo, email_final or None, tipo, ativo, json.dumps(perms_norm), revogar_sessoes, user_id),
                )
                r = cur.fetchone()
                conn.commit()
                invalidar_cache_usuario(user_id)
                return {
                    "id": r[0],
                    "username": r[1],
                    "nome_completo": r[2],
                    "tipo": r[3],
                    "ativo": r[4],
                    "permissoes": normalizar_permissoes(r[5], r[3]),
                    "email": r[6] or "",
                }
    except ValueError:
        raise
    except psycopg2.IntegrityError:
        raise ValueError("O endereço de e-mail informado já está em uso por outro usuário.")
    except Exception as e:
        log.error(f"Erro ao atualizar usuário ID={user_id}: {e}")
        raise


def atualizar_permissoes_usuario(user_id: int, permissoes: dict) -> dict:
    """Atualiza exclusivamente o conjunto de permissões granulares de um usuário."""
    _garantir_coluna_permissoes()
    validar_permissoes_entrada(permissoes)

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, username, tipo FROM usuarios WHERE id = %s;", (user_id,))
                u = cur.fetchone()
                if not u:
                    raise ValueError("Usuário não encontrado.")
                _, username, tipo = u[0], u[1], u[2]
                if tipo == "admin":
                    raise ValueError("Administradores possuem acesso total a todas as funcionalidades do sistema.")

                perms_norm = normalizar_permissoes(permissoes, tipo)
                cur.execute(
                    """
                    UPDATE usuarios
                    SET permissoes = %s::jsonb,
                        session_version = COALESCE(session_version, 1) + 1
                    WHERE id = %s
                    RETURNING id, username, nome_completo, tipo, ativo, COALESCE(permissoes, '{}'::jsonb), COALESCE(email, '');
                    """,
                    (json.dumps(perms_norm), user_id),
                )
                r = cur.fetchone()
                conn.commit()
                invalidar_cache_usuario(user_id)
                return {
                    "id": r[0],
                    "username": r[1],
                    "nome_completo": r[2],
                    "tipo": r[3],
                    "ativo": r[4],
                    "permissoes": normalizar_permissoes(r[5], r[3]),
                    "email": r[6] or "",
                }
    except ValueError:
        raise
    except Exception as e:
        log.error(f"Erro ao atualizar permissões do usuário ID={user_id}: {e}")
        raise


def redefinir_senha_usuario_por_id(user_id: int, nova_senha: str) -> dict:
    """Redefine a senha de um usuário pelo seu ID e invalida tokens/desafios de recuperação pendentes."""
    _garantir_coluna_permissoes()
    novo_hash = _hash_senha(nova_senha)
    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE usuarios SET senha_hash = %s, session_version = COALESCE(session_version, 1) + 1 WHERE id = %s RETURNING id, username, tipo, COALESCE(email, ''), nome_completo, COALESCE(supabase_auth_id, ''), session_version;",
                    (novo_hash, user_id),
                )
                r = cur.fetchone()
                if not r:
                    raise ValueError("Usuário não encontrado.")
                cur.execute(
                    "UPDATE tokens_recuperacao_senha SET usado_em = now() WHERE usuario_id = %s AND usado_em IS NULL;",
                    (user_id,),
                )
                cur.execute(
                    "UPDATE verificacoes_conta_otp SET usado_em = now() WHERE usuario_id = %s AND tipo = 'reset_senha' AND usado_em IS NULL;",
                    (user_id,),
                )
        invalidar_cache_usuario(user_id)
        log.info(
            f"Nova senha persistida em public.usuarios para '{r[1]}' (user_id={r[0]}, session_version={r[6]})."
        )
        return {
            "id": r[0],
            "username": r[1],
            "tipo": r[2],
            "email": r[3] or "",
            "nome_completo": r[4] or r[1],
            "supabase_auth_id": r[5] or "",
            "session_version": int(r[6] or 1),
        }
    except ValueError:
        raise
    except Exception as e:
        log.error(f"Erro ao redefinir senha do usuário ID={user_id}: {e}")
        raise


# ── Gerenciamento da Própria Conta (E-mail, Telefone, Confirmação) ───────────

def buscar_usuario_ativo_por_identificador(identificador: str) -> dict | None:
    """Busca um usuário ativo por e-mail ou nome de usuário (case-insensitive)."""
    _garantir_coluna_permissoes()
    identificador = (identificador or "").strip()
    if not identificador:
        return None
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, username, nome_completo, COALESCE(email, ''),
                           COALESCE(telefone, ''), COALESCE(email_confirmado, true),
                           COALESCE(supabase_auth_id, '')
                    FROM usuarios
                    WHERE ativo = true
                      AND (LOWER(email) = LOWER(%s) OR LOWER(username) = LOWER(%s))
                    LIMIT 1;
                    """,
                    (identificador, identificador),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row[0],
                    "username": row[1],
                    "nome_completo": row[2] or row[1],
                    "email": (row[3] or "").strip(),
                    "telefone": (row[4] or "").strip(),
                    "email_confirmado": bool(row[5]),
                    "supabase_auth_id": (row[6] or "").strip(),
                }
    except Exception as e:
        log.error(f"Erro ao buscar usuário ativo por identificador: {e}")
        return None


def salvar_supabase_auth_id(user_id: int, auth_id: str) -> None:
    """Associa o UUID do Supabase Auth (auth.users) ao usuário local em public.usuarios."""
    auth_id = (auth_id or "").strip()
    if not auth_id:
        return
    _garantir_coluna_permissoes()
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE usuarios SET supabase_auth_id = %s WHERE id = %s;",
                    (auth_id, int(user_id)),
                )
                conn.commit()
        invalidar_cache_usuario(user_id)
    except Exception as e:
        log.warning(f"Não foi possível salvar supabase_auth_id do usuário ID={user_id}: {e}")


def confirmar_email_usuario(user_id: int) -> dict:
    """Marca o e-mail de um usuário como confirmado após validação do OTP de primeiro acesso."""
    _garantir_coluna_permissoes()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE usuarios
                   SET email_confirmado = true
                 WHERE id = %s AND ativo = true
             RETURNING id, username, nome_completo, COALESCE(email, ''), tipo,
                       COALESCE(permissoes, '{}'::jsonb), COALESCE(session_version, 1),
                       COALESCE(telefone, ''), COALESCE(supabase_auth_id, '');
                """,
                (int(user_id),),
            )
            r = cur.fetchone()
            if not r:
                raise ValueError("Usuário não encontrado ou inativo.")
            conn.commit()
    invalidar_cache_usuario(user_id)
    return {
        "id": r[0],
        "username": r[1],
        "nome_completo": r[2] or r[1],
        "email": r[3] or "",
        "tipo": r[4],
        "permissoes": normalizar_permissoes(r[5], r[4]),
        "session_version": int(r[6] or 1),
        "telefone": r[7] or "",
        "email_confirmado": True,
        "supabase_auth_id": r[8] or "",
    }


def verificar_email_disponivel_para_usuario(user_id: int, novo_email: str) -> str:
    """Valida formato e unicidade do novo e-mail para um usuário específico."""
    _garantir_coluna_permissoes()
    email_norm = _validar_email(novo_email, obrigatorio=True)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM usuarios WHERE LOWER(email) = LOWER(%s) AND id != %s LIMIT 1;",
                (email_norm, int(user_id)),
            )
            if cur.fetchone():
                raise ValueError("Este endereço de e-mail já está vinculado a outra conta.")
    return email_norm


def atualizar_email_usuario_confirmado(user_id: int, novo_email: str) -> dict:
    """Atualiza o e-mail do usuário após validação do OTP de troca de e-mail."""
    _garantir_coluna_permissoes()
    email_norm = verificar_email_disponivel_para_usuario(user_id, novo_email)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT username, nome_completo, COALESCE(email, ''), COALESCE(supabase_auth_id, '') FROM usuarios WHERE id = %s AND ativo = true;",
                    (int(user_id),),
                )
                atual = cur.fetchone()
                if not atual:
                    raise ValueError("Usuário não encontrado ou inativo.")
                email_anterior = (atual[2] or "").strip()

                cur.execute(
                    """
                    UPDATE usuarios
                       SET email = %s,
                           email_confirmado = true
                     WHERE id = %s;
                    """,
                    (email_norm, int(user_id)),
                )
                cur.execute(
                    "UPDATE verificacoes_conta_otp SET usado_em = now() WHERE usuario_id = %s AND tipo = 'troca_email' AND usado_em IS NULL;",
                    (int(user_id),),
                )
                conn.commit()
        invalidar_cache_usuario(user_id)
        return {
            "id": int(user_id),
            "username": atual[0],
            "nome_completo": atual[1] or atual[0],
            "email_anterior": email_anterior,
            "email_novo": email_norm,
            "supabase_auth_id": atual[3] or "",
        }
    except ValueError:
        raise
    except psycopg2.IntegrityError:
        raise ValueError("Este endereço de e-mail já está vinculado a outra conta.")
    except Exception as e:
        log.error(f"Erro ao atualizar e-mail do usuário ID={user_id}: {e}")
        raise


def atualizar_telefone_usuario(user_id: int, telefone_raw: str | None) -> dict:
    """Valida, normaliza e atualiza o telefone do próprio usuário em Minha Conta."""
    _garantir_coluna_permissoes()
    telefone_novo = _validar_telefone(telefone_raw, obrigatorio=False)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT username, nome_completo, COALESCE(email, ''), COALESCE(telefone, ''), COALESCE(supabase_auth_id, '') FROM usuarios WHERE id = %s AND ativo = true;",
                    (int(user_id),),
                )
                atual = cur.fetchone()
                if not atual:
                    raise ValueError("Usuário não encontrado ou inativo.")
                telefone_anterior = (atual[3] or "").strip()
                if telefone_anterior == telefone_novo:
                    raise ValueError("O número de telefone informado é igual ao atual.")

                cur.execute(
                    "UPDATE usuarios SET telefone = %s WHERE id = %s;",
                    (telefone_novo or None, int(user_id)),
                )
                conn.commit()
        invalidar_cache_usuario(user_id)
        return {
            "id": int(user_id),
            "username": atual[0],
            "nome_completo": atual[1] or atual[0],
            "email": (atual[2] or "").strip(),
            "telefone_anterior": telefone_anterior,
            "telefone_novo": telefone_novo,
            "supabase_auth_id": atual[4] or "",
        }
    except ValueError:
        raise
    except Exception as e:
        log.error(f"Erro ao atualizar telefone do usuário ID={user_id}: {e}")
        raise


# ── Verificações OTP (Supabase Auth + Controle de Tentativas/Expiração) ──────

_TIPOS_OTP_VALIDOS = {"reset_senha", "confirmar_cadastro", "troca_email"}


def _hash_token_recuperacao(token_raw: str) -> str:
    """Gera o hash SHA-256 hexadecimal do token/challenge para armazenamento seguro no banco."""
    return hashlib.sha256((token_raw or "").strip().encode("utf-8")).hexdigest()


def gerar_hash_otp_dev(challenge_id: str, codigo_otp: str) -> str:
    """Gera HMAC-SHA256 de um código OTP de 6 dígitos gerado pelo backend (envio SMTP e fallback de console em FLASK_DEBUG=1)."""
    chave = (config.SECRET_KEY or "dev-secret").encode("utf-8")
    msg = f"{challenge_id}:{codigo_otp}".encode("utf-8")
    return hmac.new(chave, msg, hashlib.sha256).hexdigest()


def verificar_hash_otp_dev(challenge_id: str, codigo_otp: str, hash_salvo: str) -> bool:
    """Compara em tempo constante o hash HMAC-SHA256 de um código OTP gerado pelo backend (SMTP ou fallback dev)."""
    if not hash_salvo:
        return False
    esperado = gerar_hash_otp_dev(challenge_id, codigo_otp)
    return hmac.compare_digest(esperado, str(hash_salvo))


def criar_desafio_otp(
    usuario_id: int,
    tipo: str,
    email_destino: str,
    ip_solicitante: str = "",
    minutos_validade: int = 10,
    max_tentativas: int = 5,
    otp_dev_codigo: str | None = None,
) -> dict:
    """
    Cria um desafio de verificação OTP na tabela verificacoes_conta_otp.
    Invalida desafios anteriores abertos do mesmo usuário/tipo e limpa registros antigos.
    Nunca grava o código OTP em texto plano.
    """
    _garantir_coluna_permissoes()
    if tipo not in _TIPOS_OTP_VALIDOS:
        raise ValueError("Tipo de desafio OTP inválido.")
    email_norm = _validar_email(email_destino, obrigatorio=True)
    minutos = max(3, min(int(minutos_validade or 10), 60))
    limite = max(3, min(int(max_tentativas or 5), 10))

    challenge_id = secrets.token_urlsafe(32)
    challenge_hash = _hash_token_recuperacao(challenge_id)
    otp_dev_hash = gerar_hash_otp_dev(challenge_id, otp_dev_codigo) if otp_dev_codigo else None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE verificacoes_conta_otp
                   SET usado_em = now()
                 WHERE usuario_id = %s AND tipo = %s AND usado_em IS NULL;
                """,
                (int(usuario_id), tipo),
            )
            cur.execute(
                """
                DELETE FROM verificacoes_conta_otp
                 WHERE expira_em < (now() - interval '7 days');
                """
            )
            cur.execute(
                """
                INSERT INTO verificacoes_conta_otp (
                    challenge_hash, usuario_id, tipo, email_destino, otp_dev_hash,
                    tentativas, max_tentativas, expira_em, ip_solicitante
                )
                VALUES (%s, %s, %s, %s, %s, 0, %s, now() + (%s * interval '1 minute'), %s)
                RETURNING id;
                """,
                (
                    challenge_hash,
                    int(usuario_id),
                    tipo,
                    email_norm,
                    otp_dev_hash,
                    limite,
                    minutos,
                    (ip_solicitante or "")[:64],
                ),
            )
            desafio_db_id = cur.fetchone()[0]
            conn.commit()
    return {
        "id": desafio_db_id,
        "challenge_id": challenge_id,
        "usuario_id": int(usuario_id),
        "tipo": tipo,
        "email_destino": email_norm,
        "expira_minutos": minutos,
        "max_tentativas": limite,
    }


def obter_desafio_otp_ativo(challenge_id: str, tipo: str) -> dict | None:
    """Retorna os dados do desafio OTP ativo (não usado, não expirado, usuário ativo) ou None."""
    _garantir_coluna_permissoes()
    challenge_id = (challenge_id or "").strip()
    if not challenge_id or len(challenge_id) < 16 or tipo not in _TIPOS_OTP_VALIDOS:
        return None
    challenge_hash = _hash_token_recuperacao(challenge_id)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT v.id, v.usuario_id, v.tipo, v.email_destino, v.otp_dev_hash,
                           v.tentativas, v.max_tentativas, v.expira_em, v.verificado_em,
                           u.username, u.nome_completo, COALESCE(u.supabase_auth_id, '')
                    FROM verificacoes_conta_otp v
                    JOIN usuarios u ON u.id = v.usuario_id
                    WHERE v.challenge_hash = %s
                      AND v.tipo = %s
                      AND v.usado_em IS NULL
                      AND v.expira_em > now()
                      AND u.ativo = true
                    LIMIT 1;
                    """,
                    (challenge_hash, tipo),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "id": row[0],
                    "usuario_id": row[1],
                    "tipo": row[2],
                    "email_destino": row[3],
                    "otp_dev_hash": row[4],
                    "tentativas": int(row[5] or 0),
                    "max_tentativas": int(row[6] or 5),
                    "expira_em": row[7],
                    "verificado_em": row[8],
                    "username": row[9],
                    "nome_completo": row[10] or row[9],
                    "supabase_auth_id": row[11] or "",
                }
    except Exception as e:
        log.error(f"Erro ao obter desafio OTP ativo: {e}")
        return None


def registrar_falha_otp(challenge_id: str) -> dict:
    """Incrementa atomicamente as tentativas de erro de um desafio OTP e o invalida ao atingir o limite."""
    _garantir_coluna_permissoes()
    challenge_hash = _hash_token_recuperacao(challenge_id)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verificacoes_conta_otp
                       SET tentativas = tentativas + 1,
                           usado_em = CASE WHEN (tentativas + 1) >= max_tentativas THEN now() ELSE usado_em END
                     WHERE challenge_hash = %s AND usado_em IS NULL
                 RETURNING tentativas, max_tentativas, usado_em IS NOT NULL;
                    """,
                    (challenge_hash,),
                )
                row = cur.fetchone()
                conn.commit()
                if not row:
                    return {"tentativas": 0, "restantes": 0, "bloqueado": True}
                tentativas, max_t, bloqueado = int(row[0]), int(row[1]), bool(row[2])
                return {
                    "tentativas": tentativas,
                    "restantes": max(0, max_t - tentativas),
                    "bloqueado": bloqueado,
                }
    except Exception as e:
        log.error(f"Erro ao registrar falha de OTP: {e}")
        return {"tentativas": 0, "restantes": 0, "bloqueado": True}


def marcar_desafio_otp_verificado(
    challenge_id: str,
    emitir_reset_token: bool = False,
    minutos_reset: int = 10,
) -> str | None:
    """
    Marca o desafio OTP como verificado.
    - Para 'reset_senha' (emitir_reset_token=True): gera e persiste hash de reset_token curto de uso único.
    - Para 'confirmar_cadastro' / 'troca_email' (emitir_reset_token=False): consome imediatamente (usado_em = now()).
    """
    _garantir_coluna_permissoes()
    challenge_hash = _hash_token_recuperacao(challenge_id)
    reset_token = secrets.token_urlsafe(32) if emitir_reset_token else None
    reset_token_hash = _hash_token_recuperacao(reset_token) if reset_token else None
    minutos = max(5, min(int(minutos_reset or 10), 30))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if emitir_reset_token:
                cur.execute(
                    """
                    UPDATE verificacoes_conta_otp
                       SET verificado_em = now(),
                           reset_token_hash = %s,
                           reset_expira_em = now() + (%s * interval '1 minute')
                     WHERE challenge_hash = %s
                       AND usado_em IS NULL
                       AND expira_em > now()
                 RETURNING id;
                    """,
                    (reset_token_hash, minutos, challenge_hash),
                )
            else:
                cur.execute(
                    """
                    UPDATE verificacoes_conta_otp
                       SET verificado_em = now(),
                           usado_em = now()
                     WHERE challenge_hash = %s
                       AND usado_em IS NULL
                       AND expira_em > now()
                 RETURNING id;
                    """,
                    (challenge_hash,),
                )
            if not cur.fetchone():
                raise ValueError("Desafio de verificação inválido ou expirado.")
            conn.commit()
    return reset_token


def validar_reset_token_otp(reset_token: str) -> dict | None:
    """Valida o token temporário emitido após confirmação do OTP para liberar a etapa de nova senha."""
    _garantir_coluna_permissoes()
    reset_token = (reset_token or "").strip()
    if not reset_token or len(reset_token) < 16:
        return None
    reset_hash = _hash_token_recuperacao(reset_token)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT v.id, u.id, u.username, u.nome_completo, COALESCE(u.email, '')
                    FROM verificacoes_conta_otp v
                    JOIN usuarios u ON u.id = v.usuario_id
                    WHERE v.reset_token_hash = %s
                      AND v.tipo = 'reset_senha'
                      AND v.verificado_em IS NOT NULL
                      AND v.usado_em IS NULL
                      AND v.reset_expira_em > now()
                      AND u.ativo = true
                    LIMIT 1;
                    """,
                    (reset_hash,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "desafio_id": row[0],
                    "usuario_id": row[1],
                    "username": row[2],
                    "nome_completo": row[3] or row[2],
                    "email": row[4] or "",
                }
    except Exception as e:
        log.error(f"Erro ao validar reset_token OTP: {e}")
        return None


def consumir_reset_token_otp_e_redefinir_senha(reset_token: str, nova_senha: str) -> dict:
    """
    Consome atomicamente o reset_token OTP (FOR UPDATE), atualiza senha_hash (bcrypt cost 12),
    incrementa session_version e invalida desafios/tokens antigos do usuário.
    """
    _garantir_coluna_permissoes()
    reset_token = (reset_token or "").strip()
    if not reset_token or len(reset_token) < 16:
        raise ValueError("Sessão de redefinição inválida ou expirada. Solicite um novo código.")

    novo_hash = _hash_senha(nova_senha)
    reset_hash = _hash_token_recuperacao(reset_token)

    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT v.id, u.id, u.username, u.nome_completo, COALESCE(u.email, ''),
                           COALESCE(u.supabase_auth_id, '')
                    FROM verificacoes_conta_otp v
                    JOIN usuarios u ON u.id = v.usuario_id
                    WHERE v.reset_token_hash = %s
                      AND v.tipo = 'reset_senha'
                      AND v.verificado_em IS NOT NULL
                      AND v.usado_em IS NULL
                      AND v.reset_expira_em > now()
                      AND u.ativo = true
                    LIMIT 1
                    FOR UPDATE OF v;
                    """,
                    (reset_hash,),
                )
                row = cur.fetchone()
                if not row:
                    raise ValueError("Esta sessão de redefinição expirou ou já foi utilizada. Solicite um novo código.")

                desafio_id, user_id, username, nome_completo, email, supabase_auth_id = (
                    row[0], row[1], row[2], row[3] or row[2], row[4] or "", row[5] or ""
                )

                cur.execute(
                    """
                    UPDATE verificacoes_conta_otp
                       SET usado_em = now()
                     WHERE usuario_id = %s AND tipo = 'reset_senha' AND usado_em IS NULL;
                    """,
                    (user_id,),
                )
                cur.execute(
                    """
                    UPDATE tokens_recuperacao_senha
                       SET usado_em = now()
                     WHERE usuario_id = %s AND usado_em IS NULL;
                    """,
                    (user_id,),
                )
                cur.execute(
                    """
                    UPDATE usuarios
                       SET senha_hash = %s,
                           email_confirmado = true,
                           session_version = COALESCE(session_version, 1) + 1
                     WHERE id = %s
                 RETURNING id, session_version;
                    """,
                    (novo_hash, user_id),
                )
                atualizado = cur.fetchone()
                if not atualizado:
                    raise RuntimeError(
                        f"Falha ao persistir nova senha em public.usuarios para user_id={user_id} (0 linhas atualizadas)."
                    )
        invalidar_cache_usuario(user_id)
        log.info(
            f"Nova senha persistida em public.usuarios via OTP para '{username}' (user_id={user_id}, session_version={atualizado[1]})."
        )
        return {
            "usuario_id": user_id,
            "username": username,
            "nome_completo": nome_completo,
            "email": email,
            "supabase_auth_id": supabase_auth_id,
            "session_version": int(atualizado[1]),
            "desafio_id": desafio_id,
        }
    except ValueError:
        raise
    except Exception as e:
        log.error(f"Erro ao consumir reset_token OTP e redefinir senha: {e}")
        raise


# ── Rate Limiting e Bloqueio Progressivo Persistente (PostgreSQL) ────────────

def consumir_rate_limit_pg(chave: str, max_tentativas: int, janela_segundos: int) -> dict:
    """
    Incrementa atomicamente um bucket de rate limit na tabela public.rate_limits via UPSERT.
    Garante consistência entre múltiplos workers Gunicorn mesmo sem Redis.
    """
    _garantir_coluna_permissoes()
    janela = max(1, int(janela_segundos))
    limite = max(1, int(max_tentativas))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO rate_limits (chave, contagem, expira_em, atualizado_em)
                VALUES (%s, 1, now() + (%s * interval '1 second'), now())
                ON CONFLICT (chave) DO UPDATE
                SET contagem = CASE
                        WHEN rate_limits.expira_em <= now() THEN 1
                        ELSE rate_limits.contagem + 1
                    END,
                    expira_em = CASE
                        WHEN rate_limits.expira_em <= now() THEN now() + (%s * interval '1 second')
                        ELSE rate_limits.expira_em
                    END,
                    atualizado_em = now()
                RETURNING contagem,
                          GREATEST(1, CEIL(EXTRACT(EPOCH FROM (expira_em - now())))::integer),
                          FLOOR(EXTRACT(EPOCH FROM expira_em))::bigint;
                """,
                (chave, janela, janela),
            )
            contagem, retry_after, reset_epoch = cur.fetchone()
            # Limpeza probabilística (~2%) para evitar acúmulo de registros antigos
            if secrets.randbelow(50) == 0:
                cur.execute(
                    "DELETE FROM rate_limits WHERE expira_em < (now() - interval '1 hour') AND (bloqueado_ate IS NULL OR bloqueado_ate < now());"
                )
            conn.commit()
    permitido = int(contagem) <= limite
    return {
        "permitido": permitido,
        "contagem": int(contagem),
        "limite": limite,
        "restante": max(0, limite - int(contagem)),
        "retry_after": 0 if permitido else int(retry_after),
        "reset_epoch": int(reset_epoch),
    }


def verificar_lockout_pg(chave: str) -> int:
    """Retorna os segundos restantes de bloqueio progressivo ativo no PostgreSQL (0 se livre)."""
    _garantir_coluna_permissoes()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT GREATEST(0, CEIL(EXTRACT(EPOCH FROM (bloqueado_ate - now())))::integer)
                FROM rate_limits
                WHERE chave = %s AND bloqueado_ate IS NOT NULL AND bloqueado_ate > now()
                LIMIT 1;
                """,
                (chave,),
            )
            row = cur.fetchone()
            return int(row[0]) if row and row[0] else 0


def registrar_falha_lockout_pg(
    chave: str,
    janela_segundos: int,
    degraus: list[tuple[int, int]],
) -> dict:
    """
    Incrementa falhas consecutivas e aplica bloqueio progressivo (bloqueado_ate)
    conforme lista de degraus [(min_falhas, segundos_bloqueio), ...].
    """
    _garantir_coluna_permissoes()
    janela = max(60, int(janela_segundos))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO rate_limits (chave, contagem, expira_em, atualizado_em)
                VALUES (%s, 1, now() + (%s * interval '1 second'), now())
                ON CONFLICT (chave) DO UPDATE
                SET contagem = CASE
                        WHEN rate_limits.expira_em <= now() THEN 1
                        ELSE rate_limits.contagem + 1
                    END,
                    expira_em = CASE
                        WHEN rate_limits.expira_em <= now() THEN now() + (%s * interval '1 second')
                        ELSE GREATEST(rate_limits.expira_em, now() + (%s * interval '1 second'))
                    END,
                    atualizado_em = now()
                RETURNING contagem;
                """,
                (chave, janela, janela, janela),
            )
            contagem = int(cur.fetchone()[0])

            bloqueio_seg = 0
            for min_falhas, duracao in sorted(degraus, key=lambda x: x[0]):
                if contagem >= min_falhas:
                    bloqueio_seg = max(bloqueio_seg, int(duracao))

            if bloqueio_seg > 0:
                cur.execute(
                    """
                    UPDATE rate_limits
                       SET bloqueado_ate = GREATEST(
                               COALESCE(bloqueado_ate, now()),
                               now() + (%s * interval '1 second')
                           ),
                           atualizado_em = now()
                     WHERE chave = %s;
                    """,
                    (bloqueio_seg, chave),
                )
            conn.commit()
    return {"falhas": contagem, "bloqueio_segundos": bloqueio_seg}


def limpar_rate_limit_pg(chave: str) -> None:
    """Remove um bucket de rate limit / lockout do PostgreSQL."""
    _garantir_coluna_permissoes()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM rate_limits WHERE chave = %s;", (chave,))
            conn.commit()


# ── Recuperação de Senha Legada por Link de E-mail (mantida para compatibilidade)

def criar_token_recuperacao_senha(
    identificador: str,
    ip_solicitante: str = "",
    minutos_validade: int = 30,
) -> dict | None:
    """
    Busca um usuário ativo por e-mail ou username e gera um token criptográfico de uso único.
    Armazena apenas o hash SHA-256 do token no banco e invalida tokens anteriores não utilizados.
    Retorna None caso o usuário não exista, esteja inativo ou não possua e-mail cadastrado.
    """
    _garantir_coluna_permissoes()
    identificador = (identificador or "").strip()
    if not identificador:
        return None

    minutos = max(5, min(int(minutos_validade or 30), 1440))
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, username, nome_completo, COALESCE(email, '')
                    FROM usuarios
                    WHERE ativo = true
                      AND (LOWER(email) = LOWER(%s) OR LOWER(username) = LOWER(%s))
                    LIMIT 1;
                    """,
                    (identificador, identificador),
                )
                row = cur.fetchone()
                if not row:
                    return None

                user_id, username, nome_completo, email = row[0], row[1], row[2], (row[3] or "").strip()
                if not email:
                    log.warning(
                        f"Solicitação de recuperação de senha para '{username}' ignorada: usuário sem e-mail cadastrado."
                    )
                    return None

                token_raw = secrets.token_urlsafe(32)
                token_hash = _hash_token_recuperacao(token_raw)

                # Invalida eventuais tokens anteriores ainda abertos deste usuário e limpa expirados antigos
                cur.execute(
                    """
                    UPDATE tokens_recuperacao_senha
                       SET usado_em = now()
                     WHERE usuario_id = %s AND usado_em IS NULL;
                    """,
                    (user_id,),
                )
                cur.execute(
                    """
                    DELETE FROM tokens_recuperacao_senha
                     WHERE expira_em < (now() - interval '7 days');
                    """
                )
                cur.execute(
                    """
                    INSERT INTO tokens_recuperacao_senha (usuario_id, token_hash, expira_em, ip_solicitante)
                    VALUES (%s, %s, now() + (%s * interval '1 minute'), %s);
                    """,
                    (user_id, token_hash, minutos, (ip_solicitante or "")[:64]),
                )
                conn.commit()
                return {
                    "token": token_raw,
                    "usuario_id": user_id,
                    "username": username,
                    "nome_completo": nome_completo or username,
                    "email": email,
                    "expira_minutos": minutos,
                }
    except Exception as e:
        log.error(f"Erro ao criar token de recuperação de senha: {e}")
        return None


def validar_token_recuperacao_senha(token_raw: str) -> dict | None:
    """
    Verifica se o token existe, pertence a um usuário ativo, não foi utilizado e não expirou.
    Retorna os dados básicos do usuário ou None se inválido/expirado.
    """
    _garantir_coluna_permissoes()
    token_raw = (token_raw or "").strip()
    if not token_raw or len(token_raw) < 16:
        return None

    token_hash = _hash_token_recuperacao(token_raw)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT t.id, u.id, u.username, u.nome_completo, COALESCE(u.email, '')
                    FROM tokens_recuperacao_senha t
                    JOIN usuarios u ON u.id = t.usuario_id
                    WHERE t.token_hash = %s
                      AND t.usado_em IS NULL
                      AND t.expira_em > now()
                      AND u.ativo = true
                    LIMIT 1;
                    """,
                    (token_hash,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return {
                    "token_id": row[0],
                    "usuario_id": row[1],
                    "username": row[2],
                    "nome_completo": row[3] or row[2],
                    "email": row[4] or "",
                }
    except Exception as e:
        log.error(f"Erro ao validar token de recuperação de senha: {e}")
        return None


def consumir_token_e_redefinir_senha(token_raw: str, nova_senha: str) -> dict:
    """
    Consome atomicamente o token de uso único e atualiza a senha do usuário.
    Lança ValueError se o token for inválido/expirado ou se a nova senha não atender aos requisitos.
    """
    _garantir_coluna_permissoes()
    token_raw = (token_raw or "").strip()
    if not token_raw or len(token_raw) < 16:
        raise ValueError("Link de recuperação inválido ou expirado.")

    novo_hash = _hash_senha(nova_senha)
    token_hash = _hash_token_recuperacao(token_raw)

    try:
        with _get_db_transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT t.id, u.id, u.username, u.email
                    FROM tokens_recuperacao_senha t
                    JOIN usuarios u ON u.id = t.usuario_id
                    WHERE t.token_hash = %s
                      AND t.usado_em IS NULL
                      AND t.expira_em > now()
                      AND u.ativo = true
                    LIMIT 1
                    FOR UPDATE OF t;
                    """,
                    (token_hash,),
                )
                row = cur.fetchone()
                if not row:
                    raise ValueError("Este link de redefinição é inválido, já foi utilizado ou expirou. Solicite um novo link.")

                token_id, user_id, username, email = row[0], row[1], row[2], row[3] or ""

                cur.execute(
                    """
                    UPDATE tokens_recuperacao_senha
                       SET usado_em = now()
                     WHERE usuario_id = %s AND usado_em IS NULL;
                    """,
                    (user_id,),
                )
                cur.execute(
                    """
                    UPDATE usuarios
                       SET senha_hash = %s,
                           session_version = COALESCE(session_version, 1) + 1
                     WHERE id = %s
                 RETURNING id, session_version;
                    """,
                    (novo_hash, user_id),
                )
                atualizado = cur.fetchone()
                if not atualizado:
                    raise RuntimeError(
                        f"Falha ao persistir nova senha em public.usuarios para user_id={user_id} (0 linhas atualizadas)."
                    )
        invalidar_cache_usuario(user_id)
        log.info(
            f"Nova senha persistida em public.usuarios via token legado para '{username}' (user_id={user_id}, session_version={atualizado[1]})."
        )
        return {
            "usuario_id": user_id,
            "username": username,
            "email": email,
            "token_id": token_id,
            "session_version": int(atualizado[1]),
        }
    except ValueError:
        raise
    except Exception as e:
        log.error(f"Erro ao consumir token de recuperação de senha: {e}")
        raise


def excluir_usuario(user_id: int, current_user_id: int) -> dict:
    """Exclui um usuário do sistema (com proteções de integridade)."""
    if user_id == current_user_id:
        raise ValueError("Você não pode excluir sua própria conta enquanto estiver conectado.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT username, tipo FROM usuarios WHERE id = %s;", (user_id,))
            u = cur.fetchone()
            if not u:
                raise ValueError("Usuário não encontrado.")
            username, tipo = u[0], u[1]

            if tipo == "admin":
                cur.execute(
                    "SELECT COUNT(*) FROM usuarios WHERE tipo = 'admin' AND ativo = true AND id != %s;",
                    (user_id,)
                )
                outros = cur.fetchone()[0]
                if outros == 0:
                    raise ValueError("Não é possível excluir o único administrador ativo do sistema.")

            cur.execute("DELETE FROM usuarios WHERE id = %s;", (user_id,))
            conn.commit()
            invalidar_cache_usuario(user_id)
            return {"id": user_id, "username": username}


# ── Identidade da Empresa (Nome e Ícone do Cabeçalho) ────────────────────────
EMPRESA_CONFIG_PADRAO = {
    "nome_empresa": "Controle Corporativo de Despesas",
    "icone_tipo": "preset",
    "icone_preset": "cifrao",
    "icone_imagem": None,
}

ICONES_EMPRESA_PRESET_VALIDOS = {
    "cifrao",
    "predio",
    "maleta",
    "grafico",
    "escudo",
    "estrela",
    "globo",
    "loja",
    "industria",
    "engrenagem",
}

_DATA_URL_IMAGEM_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")
_MAX_ICONE_IMAGEM_BYTES = 300 * 1024  # 300 KB decodificados (logos horizontais/quadradas nítidas para PDF)
_MAX_ICONE_IMAGEM_CHARS = 420_000  # ~300 KB em base64

_schema_config_empresa_ok = False
_schema_config_empresa_lock = threading.Lock()
_config_empresa_cache: dict | None = None
_config_empresa_cache_lock = threading.Lock()


def _garantir_tabela_config_empresa() -> None:
    """Verifica em modo somente leitura a tabela de identidade da empresa."""
    global _schema_config_empresa_ok
    if _schema_config_empresa_ok:
        return
    with _schema_config_empresa_lock:
        if _schema_config_empresa_ok:
            return
        _verificar_schema_em_leitura((
            "SELECT id, nome_empresa, icone_tipo, icone_preset, icone_imagem, atualizado_em FROM public.configuracoes_empresa LIMIT 0;",
        ))
        _schema_config_empresa_ok = True


def invalidar_cache_config_empresa() -> None:
    global _config_empresa_cache
    with _config_empresa_cache_lock:
        _config_empresa_cache = None


def obter_configuracao_empresa() -> dict:
    """Retorna a configuração atual de identidade da empresa (com cache em memória e fallback seguro)."""
    global _config_empresa_cache
    _garantir_tabela_config_empresa()
    with _config_empresa_cache_lock:
        if _config_empresa_cache is not None:
            return dict(_config_empresa_cache)

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT nome_empresa, icone_tipo, icone_preset, icone_imagem "
                    "FROM public.configuracoes_empresa WHERE id = 1 LIMIT 1;"
                )
                row = cur.fetchone()
                if row:
                    cfg = {
                        "nome_empresa": (row[0] or EMPRESA_CONFIG_PADRAO["nome_empresa"]).strip(),
                        "icone_tipo": row[1] if row[1] in ("preset", "upload") else "preset",
                        "icone_preset": row[2] if row[2] in ICONES_EMPRESA_PRESET_VALIDOS else "cifrao",
                        "icone_imagem": row[3] if row[1] == "upload" and row[3] else None,
                    }
                else:
                    cfg = dict(EMPRESA_CONFIG_PADRAO)
        with _config_empresa_cache_lock:
            _config_empresa_cache = dict(cfg)
        return cfg
    except Exception as e:
        log.warning(f"Fallback para configuração padrão da empresa: {e}")
        return dict(EMPRESA_CONFIG_PADRAO)


def _validar_imagem_logo_data_url(img: str) -> str:
    """Valida formato data URL, tamanho decodificado e magic bytes reais (PNG, JPEG ou WebP)."""
    match = _DATA_URL_IMAGEM_RE.match(img)
    if not match:
        raise ValueError("Formato de imagem inválido. Envie um arquivo PNG, JPG ou WebP.")

    mime_subtipo = match.group(1).lower()
    _, _, b64_payload = img.partition(",")
    try:
        raw_bytes = base64.b64decode(b64_payload, validate=True)
    except Exception:
        raise ValueError("Conteúdo Base64 da imagem inválido ou corrompido.")

    if not raw_bytes or len(raw_bytes) > _MAX_ICONE_IMAGEM_BYTES:
        raise ValueError("A imagem selecionada excede o limite de 300 KB permitido.")

    if mime_subtipo == "png":
        assinatura_ok = raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    elif mime_subtipo == "jpeg":
        assinatura_ok = raw_bytes.startswith(b"\xff\xd8\xff")
    elif mime_subtipo == "webp":
        assinatura_ok = len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    else:
        assinatura_ok = False

    if not assinatura_ok:
        raise ValueError("O conteúdo do arquivo não corresponde a uma imagem PNG, JPG ou WebP válida.")

    return img


def salvar_configuracao_empresa(
    nome_empresa: str,
    icone_tipo: str = "preset",
    icone_preset: str = "cifrao",
    icone_imagem: str | None = None,
) -> dict:
    """Valida e persiste o nome e o ícone da empresa."""
    nome = re.sub(r"\s+", " ", (nome_empresa or "").strip())
    if len(nome) < 2:
        raise ValueError("Informe um nome da empresa com pelo menos 2 caracteres.")
    if len(nome) > 80:
        raise ValueError("O nome da empresa deve ter no máximo 80 caracteres.")

    tipo = (icone_tipo or "preset").strip().lower()
    if tipo not in ("preset", "upload"):
        raise ValueError("Tipo de ícone inválido. Escolha um ícone predefinido ou envie uma imagem.")

    preset = (icone_preset or "cifrao").strip().lower()
    if preset not in ICONES_EMPRESA_PRESET_VALIDOS:
        preset = "cifrao"

    imagem_final = None
    if tipo == "upload":
        img = (icone_imagem or "").strip()
        if not img:
            raise ValueError("Selecione uma imagem (PNG, JPG ou WebP) para usar como logo.")
        if len(img) > _MAX_ICONE_IMAGEM_CHARS:
            raise ValueError("A imagem selecionada excede o limite permitido. Use uma imagem menor.")
        imagem_final = _validar_imagem_logo_data_url(img)

    _garantir_tabela_config_empresa()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO configuracoes_empresa (id, nome_empresa, icone_tipo, icone_preset, icone_imagem, atualizado_em)
                VALUES (1, %s, %s, %s, %s, now())
                ON CONFLICT (id) DO UPDATE
                    SET nome_empresa  = EXCLUDED.nome_empresa,
                        icone_tipo    = EXCLUDED.icone_tipo,
                        icone_preset  = EXCLUDED.icone_preset,
                        icone_imagem  = EXCLUDED.icone_imagem,
                        atualizado_em = now();
                """,
                (nome, tipo, preset, imagem_final),
            )
            conn.commit()

    cfg = {
        "nome_empresa": nome,
        "icone_tipo": tipo,
        "icone_preset": preset,
        "icone_imagem": imagem_final,
    }
    with _config_empresa_cache_lock:
        _config_empresa_cache = dict(cfg)
    return cfg


def resetar_configuracao_empresa() -> dict:
    """Restaura nome e ícone da empresa para o padrão do sistema."""
    return salvar_configuracao_empresa(
        nome_empresa=EMPRESA_CONFIG_PADRAO["nome_empresa"],
        icone_tipo=EMPRESA_CONFIG_PADRAO["icone_tipo"],
        icone_preset=EMPRESA_CONFIG_PADRAO["icone_preset"],
        icone_imagem=None,
    )
