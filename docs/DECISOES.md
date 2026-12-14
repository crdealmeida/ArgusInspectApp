# Argus Inspect — decisões de especificação (v1.0, 14/12/2026)

Este documento registra as respostas dadas à revisão da especificação e as decisões tomadas
para fechar os pontos em aberto. Onde está escrito **(decisão de implementação)**, a regra não
veio da especificação: foi escolhida para manter a coerência e pode ser trocada.

## 1. Inspeção
- Uma inspeção por par **projeto + módulo**. Ela junta: a ação de desenvolvimento mais recente
  (qualquer tipo diferente de TESTAR), a ação TESTAR mais recente com o seu registro de teste,
  o pacote e os responsáveis. A listagem reproduz as colunas da planilha antiga e exporta CSV.
- Status, em ordem de fluxo: Em andamento → Disponível para homologar → Em homologação pelo
  solicitante → Item pronto para implantação → Pendente de aprovação pelo comitê CCM →
  Implantado em produção.
- "Revisar inspeção" muda o status e grava o histórico. Voltar no fluxo exige justificativa.
  **(decisão de implementação)** "Pendente CCM" e "Implantado" exigem pacote vinculado.
- Só se cria a inspeção se o módulo tiver ação registrada no projeto, e o pacote escolhido
  precisa conter o módulo.

## 2. Registro de ação
- Ligada ao **projeto** (campo obrigatório), ao módulo e a um tipo de ação.
- Tipos unificados numa tabela de domínio: Implementar, Alterar, Incluir, Testar, Analisar,
  Parametrizar, Liberar e Acompanhar (editáveis na Administração; o código TESTAR é fixo).
- "Em atraso" é um **indicador calculado** (em andamento ou bloqueada com o fim previsto vencido),
  não um status gravado.
- Status e transições:

| De | Para |
|---|---|
| Pendente | Em andamento, Cancelado, Invalidado |
| Em andamento | Concluído, Bloqueado, Suspenso, Cancelado, Invalidado |
| Bloqueado | Em andamento (só o mesmo analista), Suspenso, Cancelado |
| Suspenso | Em andamento (pode trocar o analista), Pendente, Cancelado |
| Concluído | Em andamento (reabertura com justificativa) |

- Justificativa obrigatória: bloquear, suspender, cancelar, invalidar e reabrir.
- **Apontamento de horas** (múltiplos de 0,5): obrigatório ao concluir, bloquear e suspender
  (na suspensão, no mínimo 0,5 h). As horas gastas são a soma dos apontamentos de todos os analistas.
- **Timebox**: ao iniciar, grava a data de início e copia as horas/dia do analista. O fim
  previsto é calculado em dias úteis, e o dia do início conta como o primeiro dia.
  - Suspenso → Pendente zera o timebox (analista, início e fim previsto). As horas já gastas continuam.
  - Ao retomar, o novo timebox usa o **saldo** (previstas − gastas, mínimo 0,5 h).
    **(decisão de implementação)**
  - Bloqueado mantém o analista e o timebox.
- A data de conclusão é preenchida ao concluir e volta a ficar vazia em qualquer outro status.
- **(decisão de implementação)** Um módulo só pode ter uma ação em andamento ou bloqueada por vez
  ("só um analista atua por vez").
- Projeto, módulo e tipo só podem ser trocados enquanto a ação está pendente.

## 3. Registro de teste
- É uma extensão 1:1 da ação TESTAR, criada automaticamente com ela (as horas planejadas vêm das
  horas previstas da ação).
- Status: Incluído, **Iniciado**, Em andamento, Suspenso, Cancelado, Concluído. Suspender e cancelar
  exigem justificativa. A partir de Iniciado, o analista responsável e a data de início são obrigatórios.
  Para concluir, é obrigatória a data de finalização. O status do teste é independente do status da ação.
- Campos da planilha que foram incluídos: scripts OK, % de cobertura total (além de % novo e
  % pré-existente), pendência com descrição e data de atualização da cobertura (automática).
- **Indicador** (bolinha): fica verde quando a cobertura do código novo e a total atingem as metas
  (90% por padrão, ajustáveis em Administração › Configuração), todos os scripts estão OK e não há
  pendência. Caso contrário, fica vermelho; sem percentuais, fica cinza. Isso reproduz as cores da
  planilha atual.

## 4. Módulo
- Nunca pode ter espaços. O nome é único, sem diferenciar maiúsculas de minúsculas.
- COBOL, NATURAL e JCL: de 3 a 8 caracteres, só letras maiúsculas e números. Os 3 primeiros
  caracteres são a sigla de um sistema cadastrado, e o sistema é preenchido automaticamente.
  A plataforma "Alta" é sugerida.
- JAVA e HTML: até 60 caracteres, aceita caracteres especiais e o sistema é escolhido na tela.

## 5. Pacote
- Número da requisição é único (até 30 caracteres). O sistema vem de uma tabela de siglas.
- Exige pelo menos um módulo, e só aparecem módulos com ação registrada (a ação nasce antes do pacote).
  O módulo guia, se informado, tem de estar entre os módulos do pacote. Se houver data prevista,
  o horário é obrigatório.
- Módulos de sistemas diferentes podem ficar no mesmo pacote, como acontece na planilha.
- Status: Pendente, Implantado, Cancelado (cancelar exige justificativa).

## 6. Projeto
- O par tipo + número identificador é único. Implantado exige data de implantação.
  Suspender e cancelar exigem justificativa. Toda troca de status vai para o histórico.

## 7. Feriados
- Carga automática de (ano − 1) a (ano + 10): feriados nacionais (Lei 662/1949, Lei 6.802/1980,
  Lei 9.093/1995 e Lei 14.759/2023, que criou o feriado da Consciência Negra a partir de 2024) e feriados do DF:
  Corpus Christi (Lei 72/1989) e Dia do Evangélico (Lei Distrital 963/1995). A Fundação de Brasília
  coincide com Tiradentes. Pontos facultativos (Carnaval, Quarta de Cinzas etc.) **não** entram.
- Outras datas sem expediente podem ser incluídas em Administração › Feriados. A recarga
  (`python manage.py carregar_feriados --de 2027 --ate 2040`) não sobrescreve datas existentes.

## 8. Acesso
- Login obrigatório. Há três perfis (grupos): **Gestor** (tudo), **Analista** (opera ações, testes,
  pacotes, inspeções e módulos) e **Consulta** (só leitura). Superusuário/staff acessa a Administração.
- O vínculo analista ↔ usuário é opcional e exclusivo (1:1).

## 9. Técnica
- Python 3.12+, Django 5.2 LTS, PostgreSQL (SQLite só para avaliação), Bootstrap 5.3 e
  Bootstrap Icons servidos localmente (funciona sem internet na intranet), Waitress como servidor
  e WhiteNoise para os estáticos.
- Os botões são feitos em CSS, imitando as pranchas; os PNG ficam como referência. O logo, o ícone
  e o favicon foram recortados da prancha conceito. **Troque-os pelos arquivos oficiais quando existirem**,
  em `argus/static/argus/img/`.
- Nomes no código em português (sem acentos), seguindo a especificação.
