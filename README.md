# Argus Inspect

*Inspecione, revise e garanta.*

Webapp de intranet que documenta o ciclo de inspeção de módulos e pacotes antes da implantação
em produção (ações, testes unitários, pacotes, homologação e CCM). Substitui a planilha de
controle. O Argus **não** move módulos nem controla versões.

As regras de negócio e as decisões tomadas estão em [`docs/DECISOES.md`](docs/DECISOES.md).

## Requisitos
- Python 3.12 ou 3.13 (Windows: marque *Add python.exe to PATH* na instalação)
- PostgreSQL 14 ou superior (recomendado) — ou SQLite, só para avaliação
- Os navegadores da intranet não precisam de internet: Bootstrap e ícones vêm junto com o app

## Instalação no Windows
1. Copie a pasta `argus-inspect` para o servidor (ex.: `C:\argus-inspect`).
2. Crie o banco (uma vez), no PostgreSQL:
   ```
   psql -U postgres -v senha="SENHA_DO_APP" -f scripts\criar_banco_postgres.sql
   ```
3. Dê dois cliques em **`instalar.bat`**. Ele cria o `.venv`, instala as dependências, pergunta
   os dados do banco e a porta, cria as tabelas, os perfis e os feriados, e por fim oferece criar o administrador.
4. Para iniciar, dê dois cliques em **`executar.bat`** e acesse `http://NOME-DO-SERVIDOR:8000/`.
   Para o Argus subir junto com o Windows, agende o `executar.bat` no Agendador de Tarefas
   ("Ao iniciar o sistema", "Executar estando o usuário conectado ou não") ou use o NSSM.
   Libere a porta no firewall do Windows.

## Instalação no Linux / WSL
```bash
./instalar.sh --criar-banco   # cria o usuário e o banco no PostgreSQL local (pede a senha); omita se o banco já existe
./executar.sh
```
Para rodar como serviço, use o arquivo `scripts/argus.service` (instruções dentro dele).

## Primeiro uso
1. Entre em **Administração** (menu superior) com o administrador.
2. Cadastre os **Sistemas** (siglas de 3 caracteres). Eles são obrigatórios para incluir módulos e pacotes.
3. Crie os **usuários** em Administração. Depois, em **Cadastros › Analistas**, vincule cada usuário
   ao seu analista e escolha o **nível de acesso**: 1 (tudo), 2 (tudo menos o cadastro de analistas)
   ou 3 (consulta e edita só os próprios registros). Usuário sem vínculo só consulta inspeções e ações.
4. Se quiser, ajuste as coberturas mínimas em **Cadastros › Parâmetros** (padrão: código novo acima de 84% e total acima de 74%) e inclua datas sem
   expediente em **Feriados**.
5. Nas telas do Argus: Projetos → Módulos/Analistas → Registrar ação → Pacote → Nova inspeção. Na tela do projeto, **Gerar relatório** baixa o PDF de apoio. No Painel, o filtro **Projeto** mostra os gráficos de conclusões e de ocupação dos analistas.

Para conhecer as telas sem dados reais, responda **S** a "dados de demonstração" no instalador
(ou rode `python manage.py carregar_exemplo` num banco vazio). Use isso só em banco de avaliação.

## Atualização de versão
Substitua os arquivos (mantendo `.env` e `.venv`) e rode **`atualizar.bat`** (ou `./atualizar.sh`).
Depois reinicie o Argus.

## Backup (PostgreSQL)
```
pg_dump -U argus_app -h localhost -F c -f argus_AAAAMMDD.backup argus
```
Agende diariamente e guarde fora do servidor. O `.env` também precisa de cópia segura,
porque contém a chave secreta e a senha do banco.

## Importação e ajuda

Menu **Importar**: modelos Excel/CSV de módulos, pacotes, testes e ações. Menu **Ajuda**: manual do sistema com busca. Requer `openpyxl` (instalado por `atualizar.bat`/`instalar`).

## Testes automatizados
```
.venv\Scripts\python manage.py test argus      (Windows)
.venv/bin/python manage.py test argus          (Linux)
```
No PostgreSQL, o usuário do banco precisa da permissão `CREATEDB` para rodar os testes.

## Estrutura
```
config/            configurações (lidas do .env), rotas raiz, WSGI
argus/models.py    entidades e validações de cadastro
argus/servicos/    regras de status e timebox (status.py), prazo em dias úteis, feriados
argus/views.py     telas; argus/forms.py formulários; argus/templates, argus/static
argus/management/  comandos: inicializar_argus, carregar_feriados, carregar_exemplo
servir.py          servidor Waitress para a intranet
instalar/executar/atualizar (.bat e .sh)
```

## Segurança
- `ARGUS_DEBUG=false` em uso real. O `.env` não vai para o Git e no Linux fica com permissão 600.
- A sessão expira em 8 h e ao fechar o navegador. A senha tem no mínimo 10 caracteres.
- Para HTTPS, coloque um proxy reverso (IIS/Nginx) com certificado na frente e use `ARGUS_HTTPS=true`.
