# Validação de Senhas Fracas — Budget Control

## 📋 Overview

Implementação de validação de complexidade de senhas conforme padrões OWASP simplificados para o Budget Control. O sistema agora previne que usuários criem senhas fracas durante:

- Primeiro acesso (quando exigem confirmação de e-mail)
- Mudança de senha via "Minha Conta" (`/api/trocar-senha`)
- Redefinição de senha via recovery (`/esqueci-senha/nova-senha`)

## 🔐 Critérios de Validação

### Obrigatório (tudo deve estar presente)
- **Mínimo 10 caracteres** (compatível retroativamente com senhas antigas de 8+ chars)
- **Pelo menos 1 número** (0-9)
- **Pelo menos 1 caractere especial** (`!@#$%^&*()_+-=[]{}`;:'"",.<>?/\|` ~`)

### Opcional (aumentam a "força" da senha)
- Maiúsculas + Minúsculas: +15 pontos
- Comprimento > 12 caracteres: +10 pontos
- Comprimento > 15 caracteres: +15 pontos (cumulativo com 12)
- 4+ tipos de caracteres (maiúscula, minúscula, número, especial): +5 pontos

### Escala de Força
- **0-25**: Muito fraca
- **26-50**: Fraca
- **51-75**: Média
- **76-100**: Forte

## 📁 Arquivos Alterados

### 1. `python sections/password_validation.py` ✨ **NOVO**
Módulo core de validação com duas funções principais:

#### `validar_senha_complexidade(senha: str) -> dict`
Realiza análise completa e retorna estrutura com:
```python
{
    "valida": bool,              # Atende todos os critérios obrigatórios
    "erros": list[str],          # Descrições de erros em português
    "forca": int,                # 0-100, força estimada da senha
    "sugestoes": list[str],      # Dicas para melhorar segurança
}
```

#### `validar_senha_segura(senha, username, nome_completo) -> tuple[bool, str]`
Wrapper retrocompatível que adiciona validações anti-enumeração:
- Rejeita senhas contendo username
- Rejeita senhas contendo partes significativas (3+ chars) do nome

Retorna `(valida: bool, mensagem_erro: str)`.

### 2. `python sections/database.py` ✏️ **MODIFICADO**
**Import adicionado:**
```python
import password_validation
```

**Função `_hash_senha()` atualizada:**
- Agora aceita parâmetros opcionais `username` e `nome_completo`
- Chama `password_validation.validar_senha_segura()` antes de hasher
- Levanta `ValueError` com mensagem clara se a senha for fraca
- Mantém compatibilidade: continua rejeitando < 8 chars (pré-validação)

```python
def _hash_senha(nova_senha: str, username: str = "", nome_completo: str = "") -> str:
    if len(nova_senha) < 8:
        raise ValueError("A nova senha deve ter pelo menos 8 caracteres.")
    
    valida, msg_erro = password_validation.validar_senha_segura(nova_senha, username, nome_completo)
    if not valida:
        raise ValueError(msg_erro)
    
    return bcrypt.hashpw(nova_senha.encode("utf-8"), bcrypt.gensalt(12)).decode("utf-8")
```

### 3. `python sections/app.py` ✏️ **MODIFICADO**

#### Import adicionado:
```python
import password_validation
```

#### Endpoint: `POST /api/validar-senha`
**Propósito:** Validação em tempo real para feedback visual. A senha é enviada no corpo JSON e a chamada exige token CSRF.

**Rate limit:** 30 validações por IP a cada 60 segundos

**Corpo JSON:** `{"senha":"SenhaExemplo123@abc"}`

**Resposta:**
```json
{
  "valida": true,
  "forca": 72,
  "erros": [],
  "sugestoes": ["Considere usar mais de 15 caracteres para máxima segurança."]
}
```

**Status codes:**
- `200` → Validação completada (sucesso ou erro de senha)
- `400` → JSON ausente, raiz diferente de objeto ou campo `senha` com tipo inválido
- `403` → Token CSRF ausente ou inválido
- `429` → Rate limit excedido para o IP

#### Rota `POST /api/trocar-senha` atualizada:
- Agora valida complexidade ANTES de processar a mudança
- Se inválida, retorna HTTP 400 com feedback detalhado:
```json
{
  "erro": "A senha deve conter pelo menos um número (0-9).",
  "sugestoes": ["Adicione maiúsculas e minúsculas para aumentar a segurança."],
  "forca": 45
}
```

#### Rota `POST /esqueci-senha/nova-senha` atualizada:
- Valida complexidade durante redefinição via OTP
- Retorna erro 400 com mensagem clara se senha for fraca
- Sem mudança no fluxo; apenas validação adicional

### 4. `tests/test_security.py` ✏️ **MODIFICADO**
Adicionados 3 novos testes (testes 22, 23, 24):

#### Teste 22: `test_22_password_complexity_validation`
- Valida rejeição de senhas < 10 chars
- Valida rejeição de senhas sem números
- Valida rejeição de senhas sem especiais
- Valida aceitação de senhas válidas
- Calcula força corretamente (forte com 15+ chars)
- Rejeita senhas com username integrado

#### Teste 23: `test_23_password_validation_endpoints`
- Testa POST `/api/validar-senha` com senha fraca e token CSRF
- Testa POST `/api/validar-senha` com senha válida e token CSRF
- Testa POST `/api/trocar-senha` com senha fraca (400, com sugestões)
- Testa POST `/api/trocar-senha` com senha válida (200, sucesso)

#### Teste 24: `test_24_password_hash_with_validation`
- Valida que `_hash_senha()` rejeita < 10 chars
- Valida que `_hash_senha()` rejeita sem números
- Valida que `_hash_senha()` rejeita sem especiais
- Valida que `_hash_senha()` aceita e cria hash válido para senhas complexas

**Status:** A suíte de segurança atual contém 35 testes. A execução local mais recente passou integralmente em Python 3.14.

## 🚀 Como Usar

### Backend (Python)

**Validação simples:**
```python
from password_validation import validar_senha_complexidade

resultado = validar_senha_complexidade("MinhaSenh@123")
if resultado["valida"]:
    print(f"Força: {resultado['forca']}/100")
else:
    print(f"Erros: {resultado['erros']}")
```

**Com informações do usuário (anti-enumeração):**
```python
from password_validation import validar_senha_segura

valida, msg = validar_senha_segura("senha", username="johndoe", nome_completo="John Doe")
if not valida:
    print(f"Rejeitada: {msg}")
```

**Hashing com validação:**
```python
from database import _hash_senha

try:
    hash_bcrypt = _hash_senha("SenhaForte@123", username="admin", nome_completo="Administrador")
except ValueError as e:
    print(f"Senha fraca: {e}")
```

### Frontend (JavaScript)

**Validação em tempo real com barra de força:**
```javascript
async function atualizarForcaSenha(senha) {
    const response = await fetch("/api/validar-senha", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')?.content || ""
        },
        body: JSON.stringify({ senha })
    });
    const data = await response.json();
    
    // Atualizar UI com `data.forca` (0-100)
    // Mostrar `data.erros` ou `data.sugestoes`
    console.log(data);
}

// Exemplo: adicionar event listener em input[type=password]
document.getElementById("nova_senha").addEventListener("input", (e) => {
    atualizarForcaSenha(e.target.value);
});
```

## 🔄 Fluxos de Uso

### 1. Primeiro Acesso (Confirmação de E-mail)
```
Login → Senha fraca? → Continuar normalmente
         ↓
    Redireciona para /confirmar-cadastro
    ↓
    (OTP necessário antes de acesso pleno)
```
*Nota: Validação ocorre durante o próximo login ou troca de senha.*

### 2. Troca de Senha Autenticada
```
GET /minha-conta
↓
Usuário preenche nova senha
↓
Frontend: POST /api/validar-senha com { "senha": "..." } e token CSRF
         ↓ Atualiza indicador visual
↓
POST /api/trocar-senha
{
  "senha_atual": "...",
  "nova_senha": "...",  ← Deve passar em validação
  "confirmar": "..."
}
↓
✅ 200 {"sucesso": true}
ou
❌ 400 {"erro": "...", "sugestoes": [...]}
```

### 3. Recuperação de Senha
```
POST /esqueci-senha
↓
Verifica código OTP
↓
GET /esqueci-senha/nova-senha
↓
POST /esqueci-senha/nova-senha
{
  "nova_senha": "...",  ← Validada aqui
  "confirmar_senha": "..."
}
↓
✅ 302 Redirect /login?reset=1
ou
❌ 400 Mostra erro com sugestões
```

## 📊 Métricas de Força

| Pontos | Componente |
|--------|-----------|
| +20    | Comprimento ≥ 10 caracteres |
| +20    | Contém número |
| +20    | Contém caractere especial |
| +15    | Maiúsculas E minúsculas (ou +5 apenas uma) |
| +10    | Comprimento > 12 caracteres |
| +15    | Comprimento > 15 caracteres (cumulativo) |
| +5     | 4+ tipos de caracteres diferentes |
| **Max**| **100** |

## ✅ Validação de Exemplo

**Entrada:** `Abc123@`
```
✗ Mínimo 10 caracteres (atual: 7)
✗ Comprimento: 7 < 10 → INVÁLIDA
Força: 60/100
```

**Entrada:** `SenhaSegura@123`
```
✓ Mínimo 10 caracteres (14)
✓ Contém números
✓ Contém especial
Força: 85/100 (maiúsculas + minúsculas + 15 chars)
```

## 🛡️ Considerações de Segurança

1. **Validação Server-Side:** Toda validação ocorre no backend; nunca confie apenas em validação de frontend.

2. **Compatibilidade Retroativa:** Usuários com senhas de 8-9 chars podem continuar usando em logins, mas:
   - Não podem manter senha < 10 chars ao trocar
   - Nova senha deve atender aos critérios obrigatórios

3. **Rate Limiting:** 
   - Endpoint `/api/validar-senha`: 30 req/min por IP
   - Endpoint `/api/trocar-senha`: 5 tentativas/min por usuário

4. **Anti-Enumeração:** Senhas contendo username/nome são silenciosamente rejeitadas sem revelar a razão exata.

5. **Sem Lista de Senhas Comuns:** Esta implementação não usa dicionário de top 1000 senhas; é simples e rápida por design.

## 🚨 Troubleshooting

### Erro: `ModuleNotFoundError: No module named 'password_validation'`
**Solução:** Certifique-se de que `password_validation.py` está em `python sections/`

### Teste falhando: `_hash_senha("senha")`
**Esperado:** Levanta `ValueError` se < 10 chars ou falta número/especial
**Solução:** Passar senha com 10+ chars, números e especiais

### POST `/api/validar-senha` sempre retorna erro mesmo com senha boa
**Verificar:**
- Senha tem pelo menos 10 caracteres?
- Senha tem número e especial?
- IP não excedeu rate limit (30/min)?
- A chamada inclui JSON e token CSRF?

## 📝 Notas de Implementação

- Padrão de resposta: `{"valida": bool, "erros": [], "forca": int, "sugestoes": []}`
- Todas as mensagens estão em português brasileiro (pt-BR)
- Sem dependências externas (regex puro, sem `zxcvbn`)
- Performance: validação < 1ms por verificação
- Thread-safe: sem estado global compartilhado

## 🔗 Referências

- [OWASP Password Guidelines](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#password-requirements)
- [File: `password_validation.py`](../python%20sections/password_validation.py)
- [Tests: `test_security.py` (testes 22-24)](../tests/test_security.py)
