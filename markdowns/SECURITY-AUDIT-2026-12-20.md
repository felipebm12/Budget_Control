# Auditoria de segurança e plano de correção

Data de 20 de dezembro de 2026. Repositório BudgetControl. Revisão auditada `9532eb5d781e3212f9f24e894648deec2672dfd2`.

## Resumo executivo

Foram identificados **8 achados**, sendo **6 de severidade média e 2 de severidade baixa**. Três achados médios dependem de condições de uso ou implantação que não foram verificadas em produção. Não foi confirmada vulnerabilidade crítica ou alta no escopo examinado.

As prioridades são corrigir a atomicidade da recuperação de senha, revogar sessões no logout e limitar consultas por intervalo de datas. A aplicação já apresenta controles relevantes de autenticação, autorização, CSRF, SQL parametrizado e proteção de cookies.

O resultado é uma auditoria estática acompanhada de testes locais isolados. A ausência de um achado em determinada categoria não comprova ausência de vulnerabilidades.

Nenhum código, configuração, segredo ou schema foi modificado. Esta entrega acrescenta somente este relatório. Os testes produziram registros sintéticos nos logs locais ignorados pelo Git. Foi criado um ambiente virtual temporário fora do repositório para validar as dependências declaradas.

## Escopo e método

- Backend Flask e módulos Python em `python sections/`, templates Jinja, módulos JavaScript, bibliotecas locais, scripts SQL, testes e workflow de CI.
- Revisão de autenticação, recuperação de conta, sessão, permissões, upload da identidade visual, exportações, SQL e chamadas externas.
- Inventário AST de 106 chamadas SQL em `database.py`. As referências indiretas a queries foram revisadas e usam strings estáticas com parâmetros separados.
- Verificação de arquivos sensíveis versionados, regras de ignore e histórico direcionado a arquivos `.env`.
- Leitura das instruções locais em `CLAUDE.md` e `markdowns/AI-AGENTS.md` e confronto com a arquitetura e o modelo de acesso documentados.
- Testes com Flask Test Client e mocks, sem acesso ao banco real ou aos serviços de autenticação de produção.
- A severidade considera impacto, pré-condições e controles existentes. Não foi calculada pontuação CVSS sem evidências suficientes do ambiente.

Os caminhos e números de linha abaixo se referem à revisão indicada. Intervalos representam o trecho relevante.

## Resultados dos testes

| Verificação | Resultado observado | Limite da evidência |
|---|---|---|
| Suíte existente `tests/test_security.py` | 24 testes passaram | Banco e integrações simulados |
| Reexecução em ambiente temporário com versões compatíveis com `requirements.txt` | 24 testes passaram | Python 3.14 em Windows, sem reprodução do deploy Linux |
| Sintaxe por AST | 10 arquivos Python analisados sem erro | Não substitui análise de comportamento |
| Replay de cookie legítimo após logout | Logout retornou 302 e replay em `/api/setores` retornou 200 | Usuário ativo simulado com a mesma versão de sessão |
| Datas extremas em `/api/dados` | Intervalo chegou intacto ao mock de `buscar_dados_periodo`, resposta 200 | Nenhuma consulta pesada foi executada |
| Payload JSON em formato de array | `AttributeError` ao acessar `.get` | Em produção o handler transforma a exceção em resposta 500 |
| Permissão com string `"false"` | Normalizada para `True` | A escrita de permissões exige administrador |
| PNG inválido com assinatura correta | Aceito pelo validador | Sem execução de conteúdo ou demonstração de XSS |
| Cabeçalhos forwarded em acesso WSGI direto | IP, protocolo e host substituídos pelos valores fornecidos | Depende de como o proxy/origin são expostos |
| Concorrência do reset com conexão autocommit simulada | Duas chamadas aceitas e duas alterações de senha | Simulação determinística, sem PostgreSQL local |
| `pip-audit` em ambiente temporário resolvido | 44 pacotes consultados, zero vulnerabilidades conhecidas reportadas | Inclui ferramentas da auditoria, não identifica as versões de produção |

Na execução isolada, o carregamento de dotenv foi desabilitado e `psycopg2.connect` foi bloqueado para impedir contato com o banco. O Python padrão 3.15 não tinha `psycopg2`. A execução foi recuperada usando Python 3.14 e depois repetida em um ambiente virtual temporário com as restrições do projeto.

Versões relevantes resolvidas no ambiente temporário foram Flask 3.1.3, Flask-Login 0.6.3, Werkzeug 3.1.9, psycopg2-binary 2.9.13, bcrypt 4.3.0, ReportLab 4.5.1, Gunicorn 23.0.0 e Redis 5.3.1. Esse inventário não representa um atestado do ambiente implantado.

## Achados por prioridade

### SEC-01 — Recuperação de senha com consumo não atômico do token

**Severidade média. Evidência estática forte e simulação local. Prioridade P1.**

**Localização** em `python sections/database.py`, linhas 182–185 e 204–237, e função `consumir_reset_token_otp_e_redefinir_senha`, linhas 2519–2596, especialmente 2535–2584.

**Risco** de reutilização concorrente de um token de recuperação e de atualização parcial do estado de segurança.

**Evidência** de que o pool entrega conexões com `autocommit=True`. O `SELECT ... FOR UPDATE` e os `UPDATE` posteriores são executados como transações separadas. O lock do SELECT termina antes da atualização. O `conn.commit()` final não agrupa retroativamente essas operações.

**Cenário** em que duas requisições contendo o mesmo token válido chegam simultaneamente. Ambas leem o desafio ainda disponível e prosseguem para alterar a senha. A última gravação prevalece. Uma falha entre os comandos também pode consumir o desafio sem concluir a alteração de senha. É necessário possuir o token ou uma sessão de recuperação válida. Não foi demonstrada recuperação de contas sem esse pré-requisito.

**Prova local** com duas threads e cursor simulado que sincroniza as leituras antes das escritas. Resultado `accepted, accepted`, com `password_updates=2`. O teste modela a intercalação permitida pelo código e precisa ser complementado por teste PostgreSQL.

**Patch sugerido** para abrir uma transação explícita somente nesse fluxo, manter o bloqueio até atualizar token, senha e versão de sessão, e fazer rollback de todas as etapas em erro. Outra opção é uma aquisição condicional com `UPDATE ... WHERE usado_em IS NULL ... RETURNING`, dentro da mesma transação que atualiza a senha. Preservar a configuração esperada pelo pool ao devolver a conexão. Executar os helpers de migração antes de iniciar a transação, pois alguns fazem rollback/commit quando recebem conexão existente.

**Aceite** com duas conexões PostgreSQL concorrentes. Exatamente uma redefinição deve vencer. Injetar falha entre comandos e comprovar ausência de alteração parcial. Revisar também o consumidor legado nas linhas 2854–2919, sem contabilizá-lo como uma segunda rota explorável, pois o fluxo web legado foi desativado.

### SEC-02 — Logout não revoga a sessão no servidor

**Severidade média. Confirmado em teste local. Prioridade P1.**

**Localização** em `python sections/app.py`, linhas 1924–1934. Validação de sessão nas linhas 605–628 e duração nas linhas 77–83.

**Risco** de persistência de acesso com uma cópia de cookie previamente obtida, mesmo após o usuário encerrar a sessão.

**Evidência** de que logout limpa o cookie do navegador e o cache de usuário, mas não altera `session_version` nem registra revogação da sessão. Um cookie anteriormente emitido conserva uma versão aceita pelo `load_user`.

**Prova local** com login legítimo, cópia do cookie, POST de logout com CSRF e reapresentação do mesmo cookie em outro cliente. O logout retornou 302 e `/api/setores` retornou 200. Nenhuma assinatura foi forjada ou alterada.

**Cenário** exige roubo prévio do cookie, por exemplo em dispositivo comprometido. HttpOnly, Secure e SameSite reduzem oportunidades de obtenção, mas não tornam o cookie revogável. A configuração permite renovação deslizante da sessão, sem prazo absoluto explícito de autenticação no código revisado.

**Patch sugerido** para incrementar atomicamente a versão de sessão no logout e invalidar o cache. Essa solução encerra todas as sessões da conta, decisão que deve ser explicitada na interface. Para preservar sessões de outros dispositivos, introduzir identificador de sessão com expiração e revogação server-side. Adicionar prazo absoluto se exigido pelo produto.

**Aceite** com replay do cookie anterior retornando 401 ou redirecionamento para login imediatamente após logout, inclusive em workers distintos.

### SEC-03 — Intervalos de consulta sem limite permitem trabalho excessivo

**Severidade média. Falta de limite confirmada, impacto de carga não medido. Prioridade P1.**

**Localização** em `python sections/app.py`, linhas 3131–3152, e `python sections/database.py`, linhas 871–939, especialmente `generate_series` nas linhas 879–883. Consultas detalhadas usam `fetchall()` nas linhas 1008–1053.

**Risco** de consumo excessivo de CPU, memória, tempo de conexão e workers por um usuário autenticado. Consultas detalhadas e exportações amplas também crescem com o volume de dados.

**Prova local** de GET `/api/dados?data_inicio=0001-01-01&data_fim=294276-12-31`, com banco mockado. A rota retornou 200 e encaminhou os limites sem validação. O SQL monta uma série mensal proporcional ao intervalo. Não foi executado teste de carga contra banco algum.

**Cenário** em que uma conta comum solicita repetidamente consolidações de períodos desproporcionais. O rate limit global limita a frequência, mas não o custo de uma consulta individual. Não foi encontrado `statement_timeout` configurado pelo aplicativo. O banco pode ter limite externo que não foi verificado.

**Patch sugerido** para validar formato ISO, ordem, domínio de anos e amplitude máxima antes de consultar. Definir a amplitude conforme o uso legítimo do negócio. Aplicar paginação às listagens, limites de exportação e timeout por role ou transação. Tratar cancelamento sem expor SQL ou detalhes internos.

**Aceite** com datas inválidas, invertidas e acima da amplitude retornando 400 antes de chamar a camada de dados. Validar timeout em staging e limite de linhas exportadas.

### SEC-04 — Confiança em proxy habilitada por padrão sem fronteira de rede comprovada

**Severidade média, condicional à implantação. Comportamento WSGI confirmado. Prioridade P1 se o origin estiver acessível diretamente.**

**Localização** em `python sections/config.py`, linha 52, `python sections/app.py`, linhas 69–75, 147–149 e 460–462, e `.env.example`, linhas 42–43.

**Risco** de falsificação do IP considerado pelo limitador e logs, do protocolo usado no redirecionamento HTTPS e do host considerado pela aplicação.

**Prova local** com uma requisição HTTP direta ao WSGI e `X-Forwarded-For`, `X-Forwarded-Proto` e `X-Forwarded-Host` fornecidos pelo cliente. A aplicação observou IP `198.51.100.23`, protocolo `https` e host `supplied.example`, respondendo 200 no login. O valor padrão é um proxy confiável para os três cabeçalhos.

**Cenário** exige origin exposto diretamente ou proxy que não normalize os cabeçalhos de forma compatível com a contagem configurada. Limites por usuário e CSRF continuam existentes. Não foi demonstrado bypass completo de autenticação ou de todos os limitadores.

**Patch sugerido** para usar padrão zero em execução direta e configurar a quantidade exata de hops por cabeçalho no deployment. Bloquear acesso ao origin fora dos proxies esperados, sobrescrever os forwarded headers na borda e configurar hosts aceitos. Substituir a orientação genérica que equipara diferentes provedores a uma contagem única.

**Aceite** com requisições externas de cabeçalhos falsificados sem alteração do IP confiável. Comprovar que o origin rejeita conexões diretas e que HTTPS e URLs continuam corretos pela cadeia legítima.

### SEC-05 — Contrato público de validação recebe senha na URL

**Severidade média, condicional ao uso do endpoint. Confirmado no código. Prioridade P2.**

**Localização** em `python sections/app.py`, linhas 1937–1972, especialmente 1943–1954. O teste correspondente em `tests/test_security.py`, linhas 798–816, usa GET com query string.

**Risco** de exposição de senha em access logs, telemetria e registros de URL. A presença em histórico do navegador depende da forma de navegação ou chamada. TLS e `Cache-Control: no-store` não removem a senha desses registros.

**Evidência** de GET `/api/validar-senha?senha=<valor>` com leitura de `request.args`. Não foi encontrada chamada desse endpoint no frontend atual. Portanto não há evidência de que a interface esteja transmitindo senhas dessa maneira neste momento.

**Cenário** em que uma integração ou implementação futura usa o contrato documentado. A senha passa a compor a URL visível a componentes de observabilidade e infraestrutura.

**Patch sugerido** para remover o endpoint sem consumidores ou aceitar somente POST com JSON e CSRF. Manter validação definitiva no servidor nos fluxos de criação e troca. Assegurar que logs e APM não capturem campos de senha.

**Aceite** com GET indisponível, ausência de senhas nos access logs e validação funcional preservada.

### SEC-06 — Papel privilegiado e alterações de schema no runtime ampliam o impacto de comprometimento

**Severidade média, condicional aos privilégios efetivos de produção. Evidência de desenho confirmada. Prioridade P2.**

**Localização** em `DB scripts/security_hardening_rls.sql`, linhas 9–12 e 26–36, e `python sections/database.py`, linhas 1331–1358, 1432–1514 e 2980–3017.

**Risco** de que o comprometimento do processo web permita alterar schema e acessar dados além do estritamente necessário. O script documenta uso de role `postgres / bypassrls` pelo backend. Helpers de runtime executam `ALTER TABLE` e `CREATE TABLE`.

**Cenário** pressupõe obtenção de execução no servidor ou das credenciais do backend por outra falha. O papel privilegiado amplia o alcance desse comprometimento. Não foi encontrada SQL injection ou RCE que estabeleça esse acesso inicial, nem consultados grants de produção.

**Patch sugerido** para separar a credencial de migração da credencial de runtime. Provisionar schema fora das requisições e conceder à aplicação somente as operações necessárias sobre tabelas e sequências. Planejar políticas ou grants compatíveis com o modelo de acesso do backend. Preservar o bloqueio de `anon` e `authenticated` na API pública. Não retirar privilégios em produção antes de validar a substituição e os helpers atuais.

**Aceite** com inventário de roles/grants, processo web incapaz de executar DDL e todas as operações de negócio funcionando. A API pública do Supabase deve continuar sem acesso aos dados internos.

### SEC-07 — Tipos JSON e booleanos aceitos sem validação estrita

**Severidade baixa. Confirmado em teste local. Prioridade P2.**

**Localização** em `python sections/app.py`, linhas 2289–2294, 2491–2494, 2525–2528 e 2706–2713, e `python sections/database.py`, linhas 1364–1388.

**Risco** de respostas 500 para payloads inválidos e de habilitação acidental de flags de acesso em integrações administrativas. `bool("false")` resulta em `True`.

**Prova local** com array JSON em POST `/api/setores`, autenticado e com CSRF, gerando `AttributeError` antes do tratamento local. A normalização de `{"despesas_excluir":"false"}` resulta em permissão verdadeira. `ativo` também é convertido por `bool()`.

**Cenário** de cliente defeituoso, integração ou envio manual que representa booleanos como texto. As rotas de permissões exigem administrador. Este achado não demonstra escalada autônoma de um usuário comum.

**Patch sugerido** para exigir objeto JSON, tipos exatos por campo, limites de string, enums, faixas numéricas e listas de campos aceitos. Booleanos devem aceitar exclusivamente `true` e `false` JSON, rejeitando strings, números e objetos. Aplicar a normalização estrita também na camada de persistência. Isso pode ser implementado com validadores locais, sem dependência nova.

**Aceite** com arrays, números, campos de tipo incorreto e booleanos textuais retornando 400. Campos sensíveis inesperados devem ser rejeitados ou ignorados de forma explicitamente testada.

### SEC-08 — Upload de logo verifica assinatura sem decodificar a imagem

**Severidade baixa. Confirmado em teste local. Prioridade P3.**

**Localização** em `python sections/database.py`, linhas 3066–3094. Restrição administrativa em `python sections/app.py`, linhas 3353–3355.

**Risco** de persistir arquivo inválido ou imagem de dimensões desproporcionais ao tamanho comprimido. A checagem de extensão/MIME e magic bytes não comprova que o conteúdo é uma imagem válida.

**Prova local** com uma data URL PNG contendo somente a assinatura PNG seguida de texto sem estrutura de imagem. O validador aceitou. O tamanho decodificado é limitado a 160 KB e a rota exige administrador, reduzindo a exposição.

**Cenário** de administrador ou sessão administrativa comprometida gravando conteúdo corrompido como logo. O recurso aparece também na tela pública de login. Não foi demonstrada execução no servidor, execução JavaScript, gravação arbitrária em disco ou exploração de decoder.

**Patch sugerido** para decodificar por completo com biblioteca de imagem mantida, impor dimensões e limite de pixels, recusar formatos não previstos e reencodar removendo metadados. Se adotar Pillow diretamente, declarar e fixar a dependência após a aprovação prevista pelas instruções locais, mesmo que ela já esteja presente transitivamente via ReportLab.

**Aceite** com rejeição de assinatura isolada, imagem truncada, dimensões excessivas e formato incompatível, mantendo imagens válidas pequenas.

## Cobertura dos 18 pontos solicitados

| Nº | Área | Conclusão e evidência principal |
|---|---|---|
| 1 | SQL Injection | Nenhum caminho confirmado. Valores passam separados para `%s`. Inventário de 106 chamadas e revisão das queries indiretas em `database.py`. SEC-03 envolve custo de consulta, sem injeção SQL. |
| 2 | XSS | Nenhuma execução confirmada. Jinja autoescape, serialização `tojson`, `escapeHtml` nos principais templates JS e CSP `script-src 'self'`. Existe sink de HTML em `static/js/app/usuarios.js`, linha 239, com nome no `title` de SweetAlert. Recomenda-se `titleText`. Nome é administrado por admin e CSP restringe execução, sem prova de XSS nesta auditoria. |
| 3 | CSRF | Proteção global nos métodos mutáveis em `app.py`, linhas 487–501, com token e validação de origem quando presente. Logout exige POST. Testes passaram. |
| 4 | SSRF | Nenhuma URL controlada por usuário encontrada nos pontos de saída. Google reCAPTCHA usa destino fixo e Supabase usa configuração do servidor em `app.py`, linhas 988–1059. Não foram testados serviços remotos ou redirecionamentos reais. |
| 5 | CORS | Não identificado wildcard com credenciais. Validação de origem e reflexão somente para whitelist em `app.py`, linhas 446–454 e 547–555. SEC-04 exige atenção ao host confiável. |
| 6 | RCE, eval, exec | Nenhum caminho de execução de entrada do usuário encontrado. Chamadas Redis `.eval` executam Lua constante para rate limiting, sem equivalência a eval de Python. CLIs locais exigem acesso ao host e às credenciais. |
| 7 | Prompt Injection | Não aplicável ao runtime encontrado. Não há fluxo de LLM, ingestão de prompt ou agente executando ações para usuários. Documentos para assistentes de desenvolvimento não constituem uma integração LLM de produção. |
| 8 | Session Hijacking | SEC-02. Cookies têm HttpOnly, SameSite Lax, Secure por padrão em produção e duração configurada de 8 horas. Login limpa sessão e renova CSRF. Troca de senha e versão de sessão já oferecem revogação em outros fluxos. |
| 9 | Chaves e segredos | Nenhum segredo confirmado em arquivos versionados ou bundles revisados. Existe `.env` local ignorado, sem evidência de commit no histórico direcionado. SEC-05 trata exposição potencial de senha via URL. Ver observação de manuseio de segredo abaixo. |
| 10 | Endpoints sem autenticação | Rotas de negócio revisadas exigem login. Login, recuperação, confirmação, assets e validação de senha são públicos por desenho. SEC-05 recomenda eliminar ou alterar o contrato da validação pública. |
| 11 | Mass Assignment | Binding explícito dos campos, com gestão de usuários restrita a admin. Nenhum binding genérico de todo o objeto em modelo encontrado. SEC-07 trata tipos de flags sensíveis. |
| 12 | Webhooks sem assinatura | Não aplicável. Nenhum receptor de webhook encontrado. Chamadas de saída para Supabase Auth não são webhooks. |
| 13 | Buckets/storage públicos | Nenhuma integração de bucket encontrada. Logos ficam no banco, exportações usam respostas autenticadas e não há rota identificada publicando `Exportações/`. Estado real de buckets, grants e políticas Supabase permanece não verificado. |
| 14 | Validação de entrada | SEC-03 e SEC-07. Há validações de valor monetário, datas e comprimento em vários fluxos, mas a cobertura não é uniforme. |
| 15 | Upload de arquivos | SEC-08. Existem whitelist de MIME, Base64 validado, limite de tamanho e magic bytes, com escrita administrativa. Falta validação completa de imagem e pixels. |
| 16 | Permissões de agentes/ferramentas IA | Não aplicável ao produto examinado. Nenhuma ferramenta de agente acessível por usuário encontrada. A configuração de permissões do assistente usado nesta auditoria pertence ao host, fora do runtime do repositório. |
| 17 | IDOR, BOLA, RBAC | Nenhum bypass confirmado no modelo compartilhado documentado. `admin_required` e permissões de operação são aplicadas no servidor, em `app.py`, linhas 2200–2224 e rotas de negócio. Leituras globais são previstas na documentação. Não foi encontrado isolamento por tenant. Se houver empresas independentes na mesma base, será necessário requisito e auditoria específicos antes de uso multi-tenant. |
| 18 | Authentication Bypass | Nenhum acesso sem credencial ou token legítimo confirmado. `load_user` verifica usuário e versão em `app.py`, linhas 616–628. SEC-01 afeta uso único do reset e SEC-02 afeta revogação pós-logout. Fallback OTP de desenvolvimento depende de debug e ausência da integração Supabase. |

## Segredos locais e proteção da informação

O arquivo `python sections/.env` está coberto pelo ignore local. `git ls-files` não o lista e a consulta de histórico direcionada a `.env` não apresentou commits. A presença de um `.env` ignorado, por si só, não foi classificada como vazamento do repositório.

Durante a investigação, uma leitura de configuração trouxe valores sensíveis locais para a saída de uma ferramenta. Os valores não são reproduzidos neste relatório. Essa leitura contrariou a orientação de não imprimir segredos descrita em `markdowns/AI-AGENTS.md`, descoberta integralmente depois. Trate o histórico desta sessão como sensível e considere rotacionar as credenciais afetadas, incluindo a senha de banco e a chave de sessão, conforme quem possa acessar esse histórico. Rotacionar a chave de sessão encerra sessões existentes e exige coordenação operacional. Nenhuma rotação foi executada.

O workspace está sob OneDrive. Verificar compartilhamentos, permissões de pasta, backups e sincronização do `.env`, sem presumir que haja compartilhamento público. Priorizar secret manager no deploy e acesso mínimo às credenciais. A pesquisa de histórico foi direcionada e não equivale a um scanner completo de todos os objetos e artefatos binários.

## Adendo de implementação da Fase 1

Em 20 de dezembro de 2026, após autorização explícita para a Fase 1 com revogação global, foram alterados `python sections/app.py`, `python sections/database.py`, `tests/test_security.py`, `markdowns/TRD.md`, `markdowns/ARCHITECTURE.md` e `markdowns/USER-FLOW.md`.

- Fluxos ativo e legado de consumo de tokens, redefinição administrativa e troca autenticada de senha agora usam `_get_db_transaction()`. O helper desliga autocommit durante a transação, confirma em sucesso, faz rollback em falhas e restaura o estado original antes de devolver a conexão.
- As consultas com `FOR UPDATE` colocam `LIMIT 1` antes do lock.
- Logout incrementa `session_version` no banco e invalida o cache local. Assim, todas as sessões da conta com versão anterior são rejeitadas. O padrão configurado de `USER_CACHE_TTL=0` mantém a leitura consistente entre workers.
- Se o banco não permitir revogar sessões, o cookie local ainda é encerrado e a rota retorna `503`, deixando explícita a falha de revogação das outras sessões.
- Foram acrescentados testes para replay de cookie, transação e rollback, incremento da versão, logout durante indisponibilidade do banco e concorrência simulada do token.

**Validação da fase** — `py_compile` passou para `app.py`, `database.py` e `tests/test_security.py`. A suíte completa passou com 29 testes em Python 3.14 e também foi executada sem permitir conexão ao banco real. `git diff --check` passou.

O teste concorrente usa um mock que serializa transações. Não substitui um teste com duas conexões PostgreSQL reais, ainda pendente para validar a semântica de bloqueio e rollback do servidor usado em produção. O incremento de `session_version` no logout encerra outros dispositivos da conta, conforme a opção autorizada. Nenhuma alteração ou migração no banco de produção foi executada.

**Estado** — implementação da Fase 1 concluída no código e validada em ambiente local. O avanço está pausado para sua autorização da próxima fase.

## Adendo de implementação da Fase 2

Em 20 de dezembro de 2026, após autorização para a Fase 2, foram alterados `.env.example`, `python sections/config.py`, `python sections/app.py`, `python sections/database.py`, `tests/test_security.py`, `markdowns/TRD.md`, `markdowns/ARCHITECTURE.md` e `markdowns/USER-FLOW.md`.

- O padrão de `TRUSTED_PROXY_COUNT` passou a `0`. A aplicação só confia em cabeçalhos forwarded quando a implantação configurar explicitamente o número de hops. O `.env.example` instrui verificar a cadeia e bloquear acesso direto ao origin.
- `/api/dados`, `/api/despesas` e os exports CSV/PDF validam formato, ordem e intervalo de até 3.653 dias antes de consultar o banco.
- Consultas de resumo e despesa detalhada aplicam `statement_timeout` local de 15 segundos dentro de transação e restauram autocommit ao devolver a conexão.
- A consulta de despesas busca no máximo 10.001 linhas. Rotas de listagem detalhada e exportação retornam HTTP 422 quando há mais de 10.000, pedindo filtros mais específicos.
- Foi preservado o contrato atual de lista das rotas. Nesta fase, o excesso é recusado com 422 e não paginado. Paginação fica pendente se os usuários precisarem operar com resultados acima do teto.
- Testes cobrem cabeçalhos forged ignorados no padrão, rejeição de intervalos excessivos antes de acesso a dados, teto detalhado e configuração do timeout SQL.

**Validação da fase** — `py_compile` passou para os módulos e testes. A suíte completa passou com 33 testes em Python 3.14, com dotenv desabilitado e conexão ao banco bloqueada. `git diff --check` passou. Não houve teste de carga ou execução contra PostgreSQL real.

O ambiente de produção não foi inspecionado. A mudança do padrão para zero exige configurar explicitamente `TRUSTED_PROXY_COUNT` no ambiente implantado se a aplicação depender de um proxy para identificar HTTPS. Configure `1` somente depois de verificar que há exatamente um hop confiável para os cabeçalhos usados e que o origin não é acessível diretamente. Configurações explícitas preexistentes continuam prevalecendo até serem atualizadas.

**Estado** — Fase 2 implementada e validada localmente. A auditoria e o código ainda não demonstram a topologia de produção. O avanço está pausado para autorização da fase seguinte.

## Adendo de implementação da Fase 3

Em 20 de dezembro de 2026, após autorização para a Fase 3, foram alterados `python sections/app.py`, `python sections/database.py`, `tests/test_security.py`, `markdowns/PASSWORD-VALIDATION.md`, `markdowns/TRD.md`, `markdowns/README.md` e este relatório.

- `/api/validar-senha` agora aceita somente POST com objeto JSON e token CSRF. GET com senha na query string retorna 405. O endpoint continua público e sujeito ao limite de 30 requisições por minuto por IP.
- As rotas de mutação que recebem JSON exigem objeto na raiz, esquema de campos conhecido e tipos JSON corretos. Campos desconhecidos são recusados.
- Flags de usuário, setores e orçamentos exigem booleanos JSON. Permissões desconhecidas ou com valor que não seja `true` ou `false` são recusadas antes da gravação. A normalização de dados existentes usa o padrão definido para valores armazenados malformados, sem tratar texto não vazio como permissão verdadeira.
- Os testes confirmam método POST, CSRF obrigatório, rejeição de senha com tipo errado, raiz em array, campo desconhecido e booleanos textuais para flags/permissões.

**Validação da fase** — `py_compile` passou e a suíte completa passou com 35 testes em Python 3.14, dotenv desabilitado e conexão ao banco bloqueada. `git diff --check` passou. Nenhuma senha foi colocada em URL nos novos testes.

O frontend atual não usa `/api/validar-senha`. A interface não precisou de ajuste. Consumidores externos que usavam GET precisam migrar para POST JSON e incluir o token CSRF obtido pela sessão da aplicação.

**Estado** — Fase 3 implementada e validada localmente. A progressão está pausada para autorização da fase seguinte.

## Adendo de implementação da Fase 4

Em 20 de dezembro de 2026, após autorização para preparar o menor privilégio sem aplicar alterações em produção, foram alterados `python sections/database.py`, `DB scripts/migration_runtime_least_privilege.sql`, `.env.example`, `DB scripts/security_hardening_rls.sql`, `tests/test_security.py`, `markdowns/ARCHITECTURE.md`, `markdowns/DATABASE-SCHEMA.md`, `markdowns/TRD.md` e `markdowns/README.md`.

- O runtime não contém mais `CREATE`, `ALTER`, `GRANT` ou habilitação de RLS. Os antigos helpers de criação agora executam somente `SELECT ... LIMIT 0` para verificar schema e acesso de leitura, com mensagem indicando migração e grants se algo faltar.
- A nova migração idempotente consolida as colunas e tabelas antes criadas durante requisições, cria o grupo `budgetcontrol_app` sem login, sem superuser, sem `BYPASSRLS` e sem capacidade de criar schema/roles, habilita RLS e dá grants DML às tabelas de domínio. A tabela de auditoria recebe somente INSERT. Sequências vinculadas às tabelas do domínio recebem os grants necessários.
- A role recebe políticas internas que permitem ao backend aplicar suas regras RBAC existentes. A migração para e pede revisão manual se encontrar política RLS já aplicável a `anon`, `authenticated` ou `PUBLIC`. A role pública não recebe política nova.
- O script não cria uma credencial LOGIN nem concede membership a `DB_USER`. O nome e a credencial reais não foram inspecionados. O administrador deve provisionar uma role LOGIN dedicada, membro de `budgetcontrol_app`, e configurar `DB_USER`/`DB_PASSWORD` no secret manager antes de usar esse login. O `.env.example` agora indica `budgetcontrol_login` como nome de referência.
- A migração verifica se há valores `despesas.destino` acima de 500 caracteres e aborta antes da mudança de tipo. Nenhuma linha é removida. A migração exige as tabelas base aplicadas e a role administrativa não foi usada contra produção.
- Testes novos verificam que os guards de schema só emitem SELECT e que a migração inclui a role sem `BYPASSRLS` sem comandos de remoção.

**Validação da fase** — `py_compile` passou e a suíte completa passou com 37 testes em Python 3.14, dotenv desabilitado e conexão ao banco bloqueada. `git diff --check` passou. O SQL foi revisado estaticamente. Não há PostgreSQL isolado disponível neste fluxo para executar a migração e validar catálogo/GRANT/RLS em um servidor real.

**Estado** — preparação da Fase 4 implementada localmente. A migração não foi executada em produção ou staging. Antes de qualquer ativação, o operador ainda precisa confirmar `DB_USER`, grants atuais, policies efetivas e a role LOGIN dedicada.

## Cloudflare e ferramentas de auditoria

Não foi encontrada integração local de `cloudflare/security-audit-skill` no workspace ou referência correspondente nos skills locais pesquisados. A referência a Cloudflare em `.env.example`, linha 42, é somente uma orientação de proxy. Isso não instala um skill nem comprova uso de proteção Cloudflare.

Para habilitar esse fluxo posteriormente, obter a origem oficial do skill, revisar suas instruções e permissões, fixar uma revisão e instalar no diretório de skills do agente escolhido. Configurar runner com leitura do repositório, saída de relatórios e ambiente de testes isolado. Credenciais de produção não são necessárias para a auditoria estática. Configurações Cloudflare só precisam ser fornecidas se o escopo incluir a infraestrutura correspondente. Nenhum skill foi instalado automaticamente.

Foram consultados os skills locais `codex-security:security-scan` e `codex-security:deep-security-scan`. A tentativa de iniciar o Deep Scan gerenciado falhou antes de criar uma execução. A mensagem foi `Deep Scan cannot safely start a read-only worker: the parent must provide a managed filesystem permission profile.` O host precisa disponibilizar esse perfil de permissões para o worker read-only. A auditoria local prosseguiu separadamente. Não há resultado de Deep Scan gerenciado nesta entrega.

## Plano priorizado de correção

As fases abaixo são propostas de execução. Nenhuma delas foi aplicada.

| Fase | Prioridade e objetivo | Arquivos ou configuração a modificar | Critério de conclusão |
|---|---|---|---|
| 0 | Conter exposição de informações da sessão de auditoria | Secret manager ou configuração de deploy, gestão de acesso ao histórico, credenciais locais afetadas | Acesso ao histórico avaliado e decisão de rotação executada pelo responsável. Sem registrar novos segredos em chat ou Git |
| 1 | P1, recuperação atômica SEC-01 | `python sections/database.py`, testes de integração de concorrência, documentação técnica | Um único vencedor e rollback comprovados no PostgreSQL |
| 1 | P1, revogação de logout SEC-02 | `python sections/app.py`, helper em `database.py`, `tests/test_security.py`, documentação de sessão | Cookie anterior rejeitado em todos os workers. Comportamento entre dispositivos documentado |
| 1 | P1, limites de custo SEC-03 | `app.py`, `database.py`, testes de validação, limites do banco e documentação de API | Intervalos excessivos rejeitados e consultas sujeitas a timeout |
| 1 | P1 condicional, proxy SEC-04 | `config.py`, `.env.example`, configuração do proxy e firewall/origin, testes | Cadeia real documentada, origin protegido e cabeçalhos falsificados sem efeito |
| 2 | P2, senha fora da URL SEC-05 | `app.py`, `tests/test_security.py`, documentação de API e eventuais consumidores | GET removido ou substituído por POST, sem captura de senha em logs |
| 2 | P2, menor privilégio SEC-06 | Helpers de schema em `database.py`, nova migração retrocompatível em `DB scripts/`, credenciais e grants de deploy | Runtime sem DDL, RLS e acesso funcional preservados |
| 2 | P2, contratos de entrada SEC-07 | Validadores em `app.py` e `database.py`, testes de tipos e limites | Erros 400 previsíveis e booleanos estritos |
| 3 | P3, upload SEC-08 | Validação em `database.py`, testes e eventual dependência direta aprovada | Decodificação, dimensão/pixels e reencodificação validadas |
| 3 | P3, prevenção contínua | CI, inventário de dependências, documentação, `usuarios.js` linha 239 | Scanner de segredos e dependências, versões reproduzíveis e uso de `titleText` |

### Cuidados para aplicar os patches

- Listar o diff e as migrações antes de operações destrutivas ou alterações de produção.
- Preservar CSRF, CSP, cookies, rate limits, RBAC e RLS existentes.
- Criar migrações novas, idempotentes e retrocompatíveis, sem reescrever migrações já aplicadas.
- Validar a estratégia de logout entre dispositivos antes de adotar incremento global de versão.
- Remover DDL de runtime antes de restringir a credencial, mantendo um caminho seguro de rollback de deploy.
- Aprovar novas dependências conforme as instruções locais. Usar validação manual quando suficiente.
- Atualizar `markdowns/TRD.md`, `markdowns/ARCHITECTURE.md`, documentação de API e testes juntamente com cada patch pertinente.

## Verificações complementares recomendadas

1. Em staging, consultar efetivamente roles, grants, RLS, políticas, schemas expostos e buckets do Supabase. Não assumir que executar o script RLS remove políticas permissivas preexistentes, pois o script apenas habilita RLS.
2. Reproduzir SEC-01 com PostgreSQL real e testar atomicidade de outras operações compostas que usam o mesmo pool autocommit.
3. Verificar cadeia de proxy, TLS, headers e bloqueio de acesso direto na infraestrutura real.
4. Conferir as versões realmente implantadas, gerar inventário reproduzível e adicionar auditoria de dependências ao CI. Os ranges atuais não garantem reprodução do ambiente.
5. Auditar também bibliotecas vendorizadas do navegador. Foram identificados SweetAlert2 11.26.25 e html2canvas 1.4.1 pelos cabeçalhos. O resultado do `pip-audit` não cobre esses assets.
6. Fazer busca especializada de segredos em todo o histórico, artefatos e backups, com saída redigida. A checagem de CI atual cobre nomes `.env`, sem cobrir todos os padrões de segredo.
7. Confirmar se o produto é uma instância empresarial compartilhada ou se terá isolamento entre empresas. Não presumir isolamento multi-tenant a partir do termo SaaS.

## Limitações e conclusão

Não houve acesso à produção, ao banco real, a contas de usuários reais, a políticas efetivas do Supabase, a buckets, ao proxy, ao DNS ou ao painel Cloudflare. Não foram realizados testes de carga, pentest remoto, exploração de bibliotecas nativas ou auditoria exaustiva de conteúdo binário PDF/DOCX. Os testes de integração atuais usam mocks e não cobrem a semântica transacional de PostgreSQL.

O Deep Scan gerenciado não iniciou por limitação do perfil de permissões do host. As consultas de documentação pela ferramenta web não retornaram material utilizável, portanto não são apresentadas como evidência. A evidência central deste relatório é o código local e os testes descritos. A consulta automatizada de vulnerabilidades Python foi realizada separadamente pelo `pip-audit`.

A aplicação possui uma base defensiva significativa. A aprovação para produção deve ficar condicionada à correção dos fluxos de recuperação/revogação, aos limites de custo e à confirmação dos controles de infraestrutura descritos. Não há garantia de ausência de outras vulnerabilidades fora do escopo e das condições testadas.
