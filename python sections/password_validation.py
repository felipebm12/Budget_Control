"""
Validação de Complexidade de Senhas — Budget Control SaaS

Implementa regras OWASP-alinhadas para prevenir senhas fracas:
- Mínimo 10 caracteres
- Pelo menos 1 número
- Pelo menos 1 caractere especial (!@#$%^&*)

Fornece feedback de força em escala 0-100 e lista de problemas encontrados.
"""

import re
import logging

log = logging.getLogger(__name__)

# Caracteres especiais aceitos
_CARACTERES_ESPECIAIS = r"!@#$%^&*()_+-=\[\]{};:'\",.<>?/\\|`~"


def validar_senha_complexidade(senha: str) -> dict:
    """
    Valida a complexidade de uma senha conforme critérios OWASP simplificados.

    Retorna dict com estrutura:
    {
        "valida": bool,
        "erros": list[str],  # Mensagens em português
        "forca": int,        # 0-100, onde 100 é máxima força
        "sugestoes": list[str],  # Dicas para melhorar
    }

    Critérios obrigatórios:
    - Comprimento mínimo: 10 caracteres
    - Pelo menos 1 número (0-9)
    - Pelo menos 1 caractere especial (!@#$%^&* e símbolos)

    Critérios opcionais que aumentam força:
    - Comprimento > 12 caracteres (+10 pontos)
    - Comprimento > 15 caracteres (+10 pontos adicionais)
    - Maiúsculas + minúsculas (+5 pontos)
    - Combinação de múltiplos tipos (+5 pontos)
    """
    senha = (senha or "").strip()
    erros = []
    sugestoes = []
    forca = 0

    # 1. Validar comprimento mínimo (obrigatório: 10)
    if len(senha) < 10:
        erros.append(f"A senha deve ter no mínimo 10 caracteres (atual: {len(senha)}).")
    elif len(senha) < 8:
        # Nunca deve chegar aqui (database.py já rejeita < 8), mas por segurança:
        erros.append("A senha deve ter no mínimo 8 caracteres.")
    else:
        forca += 20  # Base: comprimento >= 10

    # 2. Validar presença de números (obrigatório)
    tem_numero = bool(re.search(r"\d", senha))
    if not tem_numero:
        erros.append("A senha deve conter pelo menos um número (0-9).")
    else:
        forca += 20

    # 3. Validar presença de caracteres especiais (obrigatório)
    tem_especial = bool(re.search(f"[{re.escape(_CARACTERES_ESPECIAIS)}]", senha))
    if not tem_especial:
        erros.append(f"A senha deve conter pelo menos um caractere especial ({_CARACTERES_ESPECIAIS}).")
    else:
        forca += 20

    # 4. Validações opcionais que aumentam força
    tem_maiuscula = bool(re.search(r"[A-Z]", senha))
    tem_minuscula = bool(re.search(r"[a-z]", senha))

    if tem_maiuscula and tem_minuscula:
        forca += 15
    elif tem_maiuscula or tem_minuscula:
        forca += 5

    # 5. Bonus por comprimento extra
    if len(senha) > 15:
        forca += 15
    elif len(senha) > 12:
        forca += 10

    # 6. Bonus por múltiplos tipos de caracteres
    tipos = sum([tem_maiuscula, tem_minuscula, tem_numero, tem_especial])
    if tipos >= 3:
        forca += 5

    # Clampar força entre 0 e 100
    forca = min(100, max(0, forca))

    # Gerar sugestões
    if not tem_maiuscula or not tem_minuscula:
        sugestoes.append("Adicione maiúsculas e minúsculas para aumentar a segurança.")
    if len(senha) < 15:
        sugestoes.append("Considere usar mais de 15 caracteres para máxima segurança.")
    if tipos < 4:
        sugestoes.append("Combine diferentes tipos de caracteres (letras, números, símbolos).")

    # Determinar validade (todos os erros devem estar vazios)
    valida = len(erros) == 0

    return {
        "valida": valida,
        "erros": erros,
        "forca": forca,
        "sugestoes": sugestoes,
    }


def validar_senha_segura(senha: str, username: str = "", nome_completo: str = "") -> tuple[bool, str]:
    """
    Wrapper retrocompatível que retorna (valida: bool, mensagem_erro: str).
    Usado em database._hash_senha() para manter compatibilidade.

    Se `username` ou `nome_completo` forem fornecidos, adiciona validação extra
    contra senhas que contenham essas strings (anti-enumeração de conta).
    """
    resultado = validar_senha_complexidade(senha)

    if not resultado["valida"]:
        # Retornar o primeiro erro encontrado
        msg_erro = resultado["erros"][0] if resultado["erros"] else "Senha fraca."
        return False, msg_erro

    # Validação extra: senha não deve conter username ou nome (caso-insensitível)
    senha_lower = senha.lower()
    if username and username.lower() in senha_lower:
        return False, "A senha não deve conter seu nome de usuário."
    if nome_completo:
        # Verificar partes significativas do nome (> 3 caracteres)
        partes_nome = [p for p in nome_completo.lower().split() if len(p) > 3]
        for parte in partes_nome:
            if parte in senha_lower:
                return False, f"A senha não deve conter partes do seu nome ('{parte}')."

    return True, ""
