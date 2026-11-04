# Sistema de Matrículas — Instalar no PC de mesa da escola e mantê-lo atualizado

> Escrito com as informações que você enviou (estrutura do projeto, `requirements.txt`, `.gitignore`, Git, Google, rede e uso).
>
> **Como foi validado:** o fluxo de atualização/volta de versão pelo Git foi testado de verdade com o seu `.gitignore` (seção 7). O `backup_banco.py` foi testado nos 3 cenários. A contingência do Drive foi testada com um Drive simulado e um servidor de e-mail real (52 verificações). **Não foi testado:** os `.bat` em Windows, o Python 3.14 (testei em 3.12) e o login real do Google. Por isso há um checklist de aceite (seção 8) para você fazer no PC.

---

## 0. A decisão: instalar a partir do código (Python + Git), não como `.exe`

| Seu cenário | Consequência |
|---|---|
| Um único PC de mesa, Windows 64 bits, você é administrador, sem restrição de TI/antivírus | Instalar Python e Git é viável. |
| Você já versiona no GitHub (só `main`) e já roda do código no notebook | Atualizar vira `git pull`, igual ao que você faz hoje. |
| Python **3.14.4** no seu ambiente | Evita depender de o PyInstaller suportar o 3.14 e de falsos positivos de antivírus em `.exe` sem assinatura. |
| Existe AnyDesk | Você pode instalar e atualizar sem ir até lá. |

O `.exe` continua sendo a saída certa **se um dia você for distribuir para outras escolas**; para isso o guia `gerar-executavel.md` segue valendo. Para este PC, o caminho abaixo tem menos peças que podem quebrar.

**O que muda em relação ao seu notebook:** nada no código. O que muda é que o PC de mesa terá os dados reais, então a regra de ouro passa a ser: **o banco real nunca sai de lá** (seção 7).

---

## 1. Antes de tudo — preparar em casa (uma vez)

### 1.1 Conferir que o GitHub nunca recebeu segredos

No PowerShell, na pasta do projeto:

```powershell
git log --all --name-only --pretty=format: | Select-String -Pattern '\.env$|client_secret|token\.json|\.db$|uploads/' | Sort-Object -Unique
```

- **Não imprimiu nada** → ótimo.
- **Imprimiu algo** → esse arquivo já foi enviado ao GitHub em algum momento. Mesmo apagado, continua no histórico. Pare e me avise: é preciso trocar o `client_secret` e limpar o histórico antes de seguir.

### 1.2 Atualizar o `.gitignore`

O seu `.gitignore` já protege `.env`, `client_secret.json`, `token.json`, `*.db`, `uploads/` e logs. **Mas faltam linhas importantes:** a contingência do Drive (seção 6) guarda cópias `token.json.bak_...` e `client_secret.json.bak_...`, que têm segredos, e o backup cria `backups\`. Testei: com o `.gitignore` atual, um `git add -A` levaria o `token.json.bak_...` para o GitHub. Acrescente **ao final** do arquivo:

```gitignore
# Cópias de segurança geradas pelo sistema (contêm segredos!)
*.bak_*
token.json.*
client_secret.json.*
backups/
reinicios.log
backup.log
*.tmp
```

Observação: você ignora `*.spec`. Sem problema para este caminho (não usa PyInstaller).

### 1.3 Limpar o `requirements.txt`

O seu arquivo tem **`yt-dlp==2026.6.9`**, que não tem relação com o sistema (parece ter vindo de outro projeto no mesmo ambiente virtual). Apague essa linha. Para garantir que o PC receba **só** o necessário, o ambiente do PC será criado do zero (seção 2.4).

Se quiser conferir o que o projeto realmente importa, as bibliotecas centrais são: Flask, Flask-Login, Flask-WTF, python-dotenv, waitress, google-api-python-client, google-auth-oauthlib, google-auth-httplib2 e openpyxl.

### 1.4 Aplicar a contingência do Drive e publicar a v1.0.0

Copie para a pasta do projeto os arquivos entregues junto com este guia:

| Arquivo | O que é |
|---|---|
| `drive_manager.py` | fila de envio, página de reconexão, e-mail de alerta |
| `aplicar_contingencia_drive.py` | liga o `drive_manager` ao seu `app.py` (faz backup e confere tudo) |
| `backup_banco.py` | **substitui** o atual (agora com cópia para a nuvem) |
| `backup.bat`, `atualizar.bat`, `iniciar_servidor.bat` | rotinas do PC (o `iniciar_servidor.bat` **substitui** o atual) |

Depois:

```bat
python aplicar_contingencia_drive.py
```

- Se aparecer "aplicada com sucesso", siga. Se ele **recusar** ("este app.py é diferente do que eu conheço"), **não altera nada**: me envie o `app.py` atual (o arquivo mesmo; o atalho `.url` que você mandou antes aponta só para o seu computador).
- Para desfazer: `python aplicar_contingencia_drive.py --desfazer`.

Teste em casa: `python app.py`, entre no sistema e abra `http://localhost:5000/admin/drive`. Sem `DRIVE_ROOT_FOLDER_ID` no `.env`, a página dirá "O Drive não está configurado neste computador" — é o esperado.

Publique:

```bat
git status
git add -A
git status
git commit -m "Contingencia do Drive, backup com copia na nuvem e scripts de producao"
git tag -a v1.0.0 -m "Primeira versao de producao"
git push origin main --tags
```

> **Olhe a saída do segundo `git status` antes do commit.** Se aparecer `.env`, `token.json`, `client_secret.json`, `*.db`, `uploads/` ou qualquer `.bak_`, **pare** e revise o `.gitignore`.

### 1.5 Google Cloud — o passo que evita o sistema "morrer" em 7 dias

Você informou que o app OAuth está em **Testando**. Nesse modo o Google expira o login do Drive a cada **7 dias**. É a causa mais provável de o Drive parar um dia sem aviso. Antes de instalar:

1. Google Cloud Console → o projeto do sistema → **Google Auth Platform → Público-alvo** (na interface antiga: **Tela de consentimento OAuth**) → **Publicar app** → confirmar. Os nomes dos menus mudam com frequência; o botão que você procura é o de passar de *Testing* para *In production*.
2. **Crie um segundo cliente OAuth só para produção:** Credenciais → Criar credenciais → ID do cliente OAuth → tipo **Aplicativo para computador (Desktop app)** → nome "Producao PC escola" → baixe o JSON. Esse será o `client_secret.json` do PC. Assim, mexer nas credenciais de desenvolvimento em casa **nunca** quebra a produção (foi exatamente o que gerou o erro `invalid_client` que você viu).
3. Depois de publicar, o login mostra "O Google não verificou este app": clique em **Avançado → Acessar (não seguro)**. Para uso interno isso é esperado.
4. **O token antigo continua com o prazo de 7 dias.** Por isso o login (seção 3.3) é feito **depois** de publicar, gerando um token novo no PC.

### 1.6 Preparar o banco para levar

Com o sistema **fechado** no notebook da escola:

```bat
python backup_banco.py
```

Isso gera `backups\matriculas_AAAA-MM-DD_HHMM.db` — uma cópia consistente. **Leve esse arquivo** (pendrive), não o `alunosv3_novo.db` direto. Não leve `alunosv3.db` (é o antigo) nem arquivos `-wal`/`-shm`.

---

## 2. Preparar o PC de mesa (pode ser por AnyDesk)

### 2.1 Instalar Python 3.14.4 (64 bits)

No site python.org, baixe o instalador **Windows installer (64-bit)** da versão **3.14.4** (a mesma do seu ambiente, para as bibliotecas fixadas no `requirements.txt` instalarem iguais). Na primeira tela, marque **Add python.exe to PATH**.

### 2.2 Instalar o Git para Windows

Instalador padrão (git-scm.com), aceitando as opções sugeridas.

### 2.3 Dar ao PC acesso de **somente leitura** ao GitHub

Use uma *deploy key*: ela vale para **um** repositório, não expira e não dá permissão de escrita (se o PC for comprometido, ninguém altera seu código).

```bat
ssh-keygen -t ed25519 -C "pc-escola" -f "%USERPROFILE%\.ssh\id_ed25519_escola"
type "%USERPROFILE%\.ssh\id_ed25519_escola.pub"
```

1. Copie a linha impressa (a chave **pública**).
2. GitHub → repositório → **Settings → Deploy keys → Add deploy key** → cole, dê um nome, **deixe "Allow write access" desmarcado**.
3. Crie o arquivo `%USERPROFILE%\.ssh\config` com:
   ```text
   Host github.com
     HostName github.com
     User git
     IdentityFile ~/.ssh/id_ed25519_escola
     IdentitiesOnly yes
   ```
4. Teste: `ssh -T git@github.com` (na primeira vez pergunta se confia no GitHub: `yes`). Deve responder que autenticou, mesmo sem dar acesso a terminal.

*(Se o repositório for público, dispensa tudo isso e o `git clone` usa o endereço `https://`.)*

### 2.4 Baixar o projeto e criar o ambiente limpo

Confirme o nome do repositório; pelo que você enviou antes, é `Projeto_Matricula_v2`:

```bat
git clone git@github.com:gabriel23nonato-png/Projeto_Matricula_v2.git C:\SistemaMatriculas
cd /d C:\SistemaMatriculas
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Instale em `C:\SistemaMatriculas` — **não** em *Arquivos de Programas* (o sistema precisa gravar) e **não** em pasta sincronizada com a nuvem (OneDrive/Google Drive corrompem o SQLite em uso).

Se o Git reclamar de *"dubious ownership"*: `git config --global --add safe.directory C:/SistemaMatriculas`.

---

## 3. Configurar o sistema no PC

### 3.1 Colocar os arquivos que **não** vêm do GitHub

Por pendrive (não por e-mail nem grupo de mensagens), dentro de `C:\SistemaMatriculas\`:

| Arquivo | Origem |
|---|---|
| `.env` | você cria (seção 3.2) |
| `client_secret.json` | o do **cliente de produção** criado na 1.5 |
| `database\database\alunosv3_novo.db` | o backup da 1.6, **renomeado** para esse nome (crie as pastas `database\database`) |
| `uploads\` | copie a pasta do notebook (veja a nota abaixo) |

**Sobre `uploads\`:** na listagem que você enviou há 25 arquivos locais (ex.: `168_...`, `172_...`). Vários parecem de teste (imagens "Acer_Wallpaper", `NOTA_FISCAL.pdf`, `FOLHAS_DE_PONTO...`) e outros parecem documentos de um aluno (`172_...`). São documentos que ficaram **só no computador**, porque o Drive estava fora no momento do envio. Copie a pasta para **não perder nada** e revise na seção 3.4 antes de deixar o sistema enviá-los ao Drive.

### 3.2 Criar o `.env` do PC

Gere uma `SECRET_KEY` **nova** para o PC (PowerShell):

```powershell
[guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
```

Conteúdo do `.env` (valores entre `<...>` são seus):

```ini
SECRET_KEY=<o valor gerado acima>
DRIVE_ROOT_FOLDER_ID=<o mesmo ID que você usa hoje>

# --- E-mail de alerta (recebe SÓ quando o Drive cair) ---
ALERTA_EMAIL_PARA=<seu e-mail>
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=<conta Gmail que ENVIA o alerta>
SMTP_PASSWORD=<senha de app de 16 letras, veja 6.2>

# --- Quem pode usar a página /admin/drive (vazio = qualquer usuário logado) ---
ADMIN_USERS=<seu usuario>,<usuario da secretaria, se quiser>

# --- Segunda cópia dos backups (pasta sincronizada com a nuvem) ---
BACKUP_COPIA_EXTRA=<ex.: C:\Users\SECRETARIA\Google Drive\Backups-Matriculas>

# --- SOMENTE na 1a execução (seção 3.4). Depois APAGUE esta linha. ---
DRIVE_MANAGER_WORKER=0
```

Atualize também o `.env.example` do repositório com esses nomes (sem valores) para você não esquecer nenhum.

### 3.3 Fazer o login do Drive (depois de publicar o app, seção 1.5)

```bat
cd /d C:\SistemaMatriculas
.venv\Scripts\python.exe autenticar_drive.py
```

O navegador abre: entre com a conta Gmail do projeto, **Avançado → Acessar**, aceite. Aparece `token.json salvo`. Esse é o **único** login manual de rotina; de agora em diante a renovação é automática e, se um dia falhar, a seção 6 cobre.

### 3.4 Primeira execução com a fila desligada (revisão)

A fila automática envia ao Drive tudo que estiver "só no computador". Para não mandar arquivos de teste para as pastas reais dos alunos, a primeira vez roda com `DRIVE_MANAGER_WORKER=0` (já está no `.env`):

1. Dê duplo clique em `iniciar_servidor.bat`. A janela preta deve mostrar o servidor ligado.
2. No navegador: `http://localhost:5000` → login.
3. Abra `http://localhost:5000/admin/drive` e olhe a **Fila de envio**. (Com a rotina desligada, o painel **não testa** o Drive e mostra só o último estado conhecido; a checagem real começa no passo 5. O botão "Verificar agora" também só funciona com a rotina ligada.)
4. Para cada item da fila: é documento real? Se sim, deixe. Se é teste, exclua o documento na tela do aluno e apague o arquivo em `uploads\`.
5. Pare o servidor (feche a janela), **apague a linha `DRIVE_MANAGER_WORKER=0`** do `.env` e abra de novo. A partir daqui a fila e a checagem do Drive funcionam sozinhas.
6. Cerca de 10 segundos depois, em `/admin/drive`, o painel deve mostrar **"Drive funcionando"** com a hora do último teste. Se ficar vermelho, a mensagem diz o motivo.

---

## 4. Rede, energia e inicialização

### 4.1 Liberar o acesso dos outros computadores (Prompt como Administrador)

```bat
netsh advfirewall firewall add rule name="Sistema Matriculas" dir=in action=allow protocol=TCP localport=5000 profile=any remoteip=LocalSubnet
```

O `remoteip=LocalSubnet` limita a regra à **rede local**, funcionando mesmo se o Windows tratar o Wi-Fi como "pública". Os outros PCs acessam por `http://NOME-DO-PC:5000` (descubra o nome com `hostname`). Se o nome não resolver, use o IP (`ipconfig`) e peça para **reservar esse IP** no roteador, senão ele pode mudar.

Se mesmo assim outro PC não conectar no Wi-Fi: alguns roteadores têm *isolamento de clientes/AP isolation* ligado, que impede os aparelhos de se enxergarem.

### 4.2 Energia

Você tem só estabilizador, sem nobreak. Queda de energia no meio de uma gravação é o principal risco de dano ao banco. O modo de gravação usado (WAL) reduz o risco e o backup cobre o resto, mas **um nobreak pequeno é o investimento mais barato para a segurança dos dados**.

Impeça o PC de suspender (suspensão derruba o servidor):

```bat
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
```

### 4.3 Iniciar com o Windows

`Win + R` → `shell:startup` → coloque ali um **atalho** do `C:\SistemaMatriculas\iniciar_servidor.bat`. Ele sobe quando o usuário entra no Windows e **reinicia sozinho** se o sistema parar (anota o motivo em `reinicios.log`). Feche a janela preta para encerrar de vez.

---

## 5. Backups

### 5.1 Agendar (Prompt como Administrador)

```bat
schtasks /create /sc daily /st 12:30 /tn "Backup Matriculas almoco" /tr "C:\SistemaMatriculas\backup.bat"
schtasks /create /sc daily /st 17:30 /tn "Backup Matriculas fim do dia" /tr "C:\SistemaMatriculas\backup.bat"
```

Cada execução cria `backups\matriculas_...db` (guarda os 30 mais recentes), confere a integridade da cópia e, por causa do `BACKUP_COPIA_EXTRA`, copia também para a pasta da nuvem. O resultado fica em `backup.log`. O backup **funciona com o sistema ligado**.

### 5.2 Sobre a nuvem

- Use a pasta sincronizada **só para as cópias** (arquivos `.db` de backup), nunca para o sistema em uso.
- O backup contém dados de crianças e responsáveis: a conta da nuvem deve ser **da escola/controlada por ela**, com acesso restrito.
- Se `backup.log` mostrar "a cópia extra FALHOU", a nuvem está fora do ar ou a pasta mudou: o backup local existe, mas a cópia externa não.

### 5.3 **Teste a restauração uma vez** (backup que nunca foi restaurado é só esperança)

1. Feche o sistema.
2. Em `database\database\`, **apague** `alunosv3_novo.db`, `alunosv3_novo.db-wal` e `alunosv3_novo.db-shm` (se existirem).
3. Copie um arquivo de `backups\` para `database\database\alunosv3_novo.db`.
4. Abra o sistema e confira se os alunos aparecem.

---

## 6. Contingência do Google Drive (C + E + F)

### 6.1 O que ela faz

| Situação | O que acontece |
|---|---|
| Drive cai (login expirou, `invalid_client`, internet) | O sistema **continua funcionando**. Os anexos novos ficam em `uploads\` e a tela avisa o usuário. Não espera timeout: salva local na hora. |
| Drive volta | A **fila** envia sozinha os anexos guardados, na pasta certa do Drive. |
| Alerta | **1 e-mail por queda**, e **nenhum quando volta**. Falha só de internet só avisa depois de 3 checagens seguidas (≈ 15 min) para não incomodar por oscilação. Falha de login avisa na hora, porque precisa de uma pessoa. |
| Precisa refazer o login | Página `/admin/drive` → **Reconectar Drive**. |
| Precisa trocar o `client_secret.json` | Na mesma página, **Enviar client_secret.json**, depois **Reconectar Drive**. |

Além disso, as chamadas ao Drive passam a ser feitas **uma por vez**: o cliente do Google não é seguro para uso simultâneo por várias threads, e a fila é uma thread a mais. Efeito colateral: dois uploads grandes ao mesmo tempo esperam um pelo outro.

### 6.2 Configurar o e-mail

Para enviar pela conta Gmail do projeto é preciso uma **senha de app**:

1. Na conta Google (a que envia): **Segurança → Verificação em duas etapas** (ative, se ainda não estiver) → **Senhas de app** → crie uma → copie as 16 letras para `SMTP_PASSWORD`. *(Os nomes dos menus podem variar.)*
2. Nunca use a senha normal da conta.
3. Na página `/admin/drive`, clique em **Enviar e-mail de teste**. Chegou? Está pronto. (Esse botão é o único jeito de gerar e-mail sem o Drive ter caído.)

### 6.3 Testar que o alerta funciona (sem quebrar nada)

1. Feche o sistema, renomeie `token.json` para `token.json.off` e abra o sistema.
2. Em `/admin/drive`, clique em **Verificar agora**. Em instantes o painel vira **vermelho** e **chega 1 e-mail**.
3. Faça uma matrícula com um anexo: ela salva normalmente, com aviso na tela.
4. Feche, renomeie de volta para `token.json`, abra e clique em **Verificar agora**. O painel volta a **verde** e o anexo sobe sozinho. Nenhum e-mail novo.

### 6.4 Se o Drive cair de verdade

1. Chega o e-mail. Veja a causa no corpo dele.
2. **Login/credenciais:** alguém no PC abre `/admin/drive` → **Reconectar Drive** → entra na conta Google. O navegador abre **no PC do sistema** (não no computador de quem clicou). Se o erro citar `invalid_client`, envie antes um `client_secret.json` novo.
3. **Internet:** normalmente nada a fazer.
4. Nada se perde: o que foi anexado nesse período está em `uploads\` e sobe sozinho depois.

> Você decidiu não depender de acesso remoto nem de enviar token gerado em casa. Esta seção funciona sem nenhum dos dois: a própria secretaria resolve pela página (precisa saber a senha da conta Google, ou ter alguém que saiba).

---

## 7. Como enviar manutenções e edições

### 7.1 Regras de ouro

1. **O banco real nunca sai do PC de mesa.** Em casa, trabalhe com banco **fictício** (rodar `python app.py` numa pasta sem banco cria um vazio; `python criar_usuario.py` cria seu usuário). Para investigar um problema real, peça **uma cópia do backup** e apague depois.
2. **Nunca edite arquivos direto no PC da escola.** Tudo passa por casa → GitHub → PC. Um arquivo alterado lá faz o `git pull` falhar.
3. **Nunca rode `git clean -fdx` no PC.** Testei: ele **apagaria** `.env`, banco, `uploads`, tokens e backups (tudo que o Git ignora).
4. **Mudanças no banco só acrescentam** colunas/tabelas (o `app.py` já cria o que falta ao iniciar). Evite apagar/renomear colunas: voltar de versão deixa de ser seguro.

### 7.2 Seu fluxo (em casa)

```bat
:: 1) desenvolva e teste com banco fictício
:: 2) confira o que vai subir
git status
:: 3) publique
git add -A
git commit -m "Descricao curta do que mudou"
git tag -a v1.1.0 -m "O que mudou nesta versao"
git push origin main --tags
```

Use uma **etiqueta (tag) a cada versão** que for para a escola. Ela é o botão de "voltar".

### 7.3 O que fazer no PC da escola

Fora do horário de atendimento, de preferência:

1. **Feche a janela preta** do servidor.
2. Dê duplo clique em `atualizar.bat` (ou rode-o por AnyDesk).
3. Ele: faz o **backup** do banco (e **para** se o backup falhar) → baixa a versão nova do GitHub → atualiza as bibliotecas → mostra a versão instalada.
4. Abra `iniciar_servidor.bat` e teste: login, a lista de alunos, abrir uma ficha e `/admin/drive`.

### 7.4 Voltar para uma versão anterior

```bat
atualizar.bat v1.0.0
```

(Testado: o código volta e **todos** os dados ficam intactos; para atualizar de novo, `atualizar.bat` sem argumento volta para a `main`.) Se a versão nova tiver alterado o banco e o sistema antigo não funcionar com ele, restaure o backup feito pelo `atualizar.bat` (seção 5.3).

### 7.5 Checklist de cada versão

- [ ] Testei em casa com banco fictício
- [ ] Se mudei bibliotecas: `requirements.txt` atualizado (sem `yt-dlp`)
- [ ] `git status` sem arquivos sensíveis antes do commit
- [ ] Etiqueta criada e enviada (`--tags`)
- [ ] Atualizei fora do horário de uso e testei o login e uma ficha

---

## 8. Checklist de aceite (faça no PC antes de liberar o uso)

- [ ] `iniciar_servidor.bat` sobe e o login funciona em `http://localhost:5000`
- [ ] Os alunos aparecem (o banco certo foi carregado)
- [ ] De **outro computador**: `http://NOME-DO-PC:5000` abre e salva uma matrícula
- [ ] Matricular o **mesmo aluno duas vezes** → o sistema avisa e não duplica
- [ ] Anexar um documento → aparece na pasta certa do Drive
- [ ] `/admin/drive` mostra "Drive funcionando" e o **e-mail de teste chega**
- [ ] O teste da seção 6.3 (token renomeado) deu o resultado esperado
- [ ] Imprimir uma ficha
- [ ] `backup.bat` gera arquivo em `backups\` **e** na pasta da nuvem
- [ ] A restauração da seção 5.3 foi testada uma vez
- [ ] Reiniciar o Windows → o sistema sobe sozinho
- [ ] `atualizar.bat` rodou uma vez (mesmo sem novidade) e terminou sem erro

---

## 9. Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Fecha na hora ao abrir | `.env` ausente ou sem `SECRET_KEY` | Criar `.env` na pasta do projeto |
| `ModuleNotFoundError` | Ambiente não instalado | `.venv\Scripts\python.exe -m pip install -r requirements.txt` |
| Outro PC não conecta | Firewall, nome do PC, isolamento do Wi-Fi | Seção 4.1 |
| Drive "fora" depois de ~1 semana | App OAuth ainda em *Testing* | Seção 1.5 e depois refazer o login |
| `invalid_client` | `client_secret.json` mudou/foi apagado, ou não combina com o `token.json` | Enviar o `client_secret.json` correto em `/admin/drive` e **Reconectar** |
| `atualizar.bat` falha no Git | Sem internet, deploy key, ou arquivo editado no PC | Ler a mensagem; `git status` mostra o que foi alterado |
| `database is locked` | Banco aberto em outro programa ou em pasta sincronizada | Fechar o outro programa; mover o sistema para `C:\SistemaMatriculas` |
| Sistema parou sem erro na tela | Causa ainda não identificada | Guardar `servidor.log`, `diagnostico.log` e `reinicios.log` |

---

## 10. O que ainda é risco ou pendência

- **Sem nobreak** (seção 4.2).
- **O sistema roda em HTTP** na rede local: a senha trafega sem criptografia no Wi-Fi da escola. Aceitável em rede interna confiável; se o Wi-Fi for compartilhado com visitantes, vale separar.
- **Dados de crianças (LGPD):** definir quem acessa o quê, por quanto tempo guardar, e manter Drive e nuvem de backup em contas controladas pela escola. A conta Gmail dedicada ao projeto é melhor que uma pessoal, mas uma conta institucional seria o ideal no futuro.
- **`transformaMatriculas.py` ainda não deve ser usado para importar fichas:** ele grava na tabela antiga (`alunosImportados`) e os alunos não aparecem no sistema. A correção está pendente.
- **Limpeza opcional do repositório:** `get_db_corrigido.py`, o `migrar_banco.py` da raiz, `rodar_servidor.py` (o `app.py` já usa o Waitress) e `__pycache__\drive_serviceAntigo...` são sobras.
- **Não testado por mim:** Windows (`.bat`), Python 3.14 e o login real do Google (veja o topo).
