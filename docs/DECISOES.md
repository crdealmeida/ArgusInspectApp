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
- **Indicador** (bolinha): fica verde quando a cobertura do código novo está **acima de 84%** e a total
  (pré-existente) **acima de 74%**, todos os scripts estão OK e não há
  pendência. Os dois mínimos ficam na tabela de parâmetros (Cadastros › Parâmetros; só o nível 1
  altera, os demais consultam). "Acima de" é estrito: exatamente 84% ou 74% ainda fica vermelho.
  Caso contrário, fica vermelho; sem percentuais, fica cinza. Isso reproduz as cores da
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

## 8. Acesso (revisão de 16/12/2026)
O acesso depende do **nível do analista vinculado ao usuário** do Django (campo "nível de acesso"
no cadastro de analistas). Grupos do Django não são mais usados nas telas.

| Situação | O que pode |
|---|---|
| Usuário sem vínculo com analista (ou analista inativo) | Só consultar inspeções e ações (listas, detalhes e exportação CSV), num painel próprio de consulta |
| Nível 1 | Tudo: incluir, alterar e consultar em todas as telas, inclusive o cadastro de analistas |
| Nível 2 | Tudo, exceto o cadastro de analistas: só lista os analistas com nome, cargo e horas/dia |
| Nível 3 | Consulta tudo (analistas só com nome, cargo e horas/dia) e altera **somente** as inspeções, testes e ações vinculados a ele |

- Vínculo no nível 3: a **ação** é dele quando ele é o analista responsável. Ação pendente sem
  responsável também pode ser assumida por ele, e ao iniciar o responsável passa a ser ele mesmo.
  O **teste** é dele quando ele é o responsável pelo teste ou pela ação TESTAR. A **inspeção** é dele
  quando ele atuou em alguma ação (ou teste) daquele módulo no projeto. Alterar inclui mudar status.
  O nível 3 não inclui registros.
- Listas de ações e testes têm o filtro "Só os meus".
- Superusuário do Django vale como nível 1, para ninguém ficar trancado fora do sistema.
- Analistas existentes antes desta versão ficam com nível 3 (o mais restrito). Promova quem precisar.
- **Decisão sobre o painel:** em vez de um sistema separado, o usuário sem vínculo usa as mesmas
  telas de consulta, com menu reduzido (Painel, Inspeções, Ações), sem botões de edição e com um
  painel inicial próprio que explica a restrição. Assim as listas não ficam duplicadas e as regras
  valem num só lugar (`argus/acesso.py`). O bloqueio é feito no servidor, não só escondendo botões.
- A exclusão de registros ainda não existe nas telas. Quando for criada, `acesso.py` já aplica a regra: o nível 1 exclui tudo, o nível 2 exclui tudo menos analistas, e o nível 3 e quem não tem vínculo não excluem.
- A **Administração** do Django (sistemas, feriados, configuração e usuários) continua restrita
  a usuários marcados como *membro da equipe* (staff) ou superusuário.

## 9. Relatório PDF do projeto (16/12/2026)
- Botão **Gerar relatório** na tela do projeto; o PDF é sempre do projeto aberto. Quem vê projetos
  (níveis 1 a 3) pode gerar; usuário sem vínculo, não.
- Seções: 1 Projeto (ID, título, descrição, implantação), 2 Equipe (primeira ação e última conclusão),
  3 Pacotes (ordenados por módulo guia, com a lista de módulos por requisição), 4 Testes (ordenados
  por analista e módulo), 5 Pendências (inspeção, ação, teste). Rodapé: título, página X de Y e data/hora.
- Símbolo de atenção e "Requer atenção" (vermelho): inspeção não implantada, ação não concluída
  (exceto invalidada) e teste não finalizado ou com cobertura não satisfatória.
- Teste cancelado é tratado como invalidado: fica fora dos alertas e das pendências.
- Satisfatório = % novo **maior que** o mínimo e % total **maior que** o mínimo (Parâmetros).
  Teste sem os dois percentuais aparece como "Sem cobertura" e com alerta.
- Pacotes cancelados não entram. A quantidade e a lista de módulos são as do pacote inteiro.
- Nome do arquivo: `ID - título - AAAA-MM-DD_HHMM.pdf`, sem caracteres inválidos no Windows.
- A seção 5.3 só remete à seção 4, para não repetir a lista de testes.

## 10. Painel por projeto e gráficos (16/12/2026)
- O painel ganhou o filtro **Projeto** (vazio = todos). Com projeto escolhido, os números por status,
  as ações em atraso, os testes (bolinhas) e as próximas implantações passam a valer só para ele, e os
  links dos números abrem as listas já filtradas pelo mesmo projeto.
- Gráficos (só com projeto escolhido; também aparecem para usuário sem vínculo, que já consulta ações):
  1. **Ações concluídas por data de conclusão**: colunas por dia, só ações com status Concluído.
  2. **Ocupação dos analistas**: linha do tempo de cada analista, do início da primeira ação até a
     conclusão da última. O % ao lado do nome = dias úteis com ao menos uma ação dele em curso ÷ dias
     úteis do período (fins de semana e feriados cadastrados não contam).
- Intervalo de uma ação: início do timebox até a conclusão; ação em andamento ou bloqueada vai até
  hoje; ação suspensa ou cancelada termina na data em que saiu de andamento. Ações invalidadas e ações
  sem analista ou sem início não entram. Ações simultâneas do mesmo analista ficam em raias separadas.
- Os gráficos são SVG gerados no servidor (sem biblioteca JS e sem internet), com dica ao passar o
  mouse ou focar e versão em tabela ("Ver como tabela"). Cor: azul da paleta; ação concluída = cheio,
  em curso ou interrompida = vazado.

## 11. Importação em lote e ajuda (17/12/2026)

- Importa **módulos, pacotes, testes e ações** de .xlsx ou .csv (limites: 5 MB, 5.000 linhas). **Somente analista nível 1** (e superusuário): o menu não aparece e as URLs retornam acesso negado para os demais.
- Modelos gerados pelo sistema; colunas obrigatórias com `*` no título; a aba "Instruções" documenta as colunas.
- **Chave de existência** (registro existente é ignorado, nunca atualizado): módulo = nome (sem diferenciar caixa); pacote = requisição; teste = projeto + módulo com ação Testar não cancelada/invalidada; ação = projeto + módulo + tipo (idem).
- **Log permanente** de cada carga concluída (`LogImportacao`): usuário, data/hora, arquivo, projeto, quantidades e resultado por linha; tela Importar › Histórico (só nível 1). Carga cancelada no painel não gera log.
- Cada linha grava em transação própria: erro em uma não bloqueia as demais; o resultado lista o motivo por linha.
- Módulos e pacotes gravam direto; testes e ações passam por um **painel de vínculo de analista** (por linha ou "mesmo analista para todas"), com prévia antes de gravar.
- Ações importadas nascem **Pendentes**; ação do tipo Testar não entra pela planilha de ações. A ação Testar criada pela planilha de testes também nasce Pendente.
- **Projeto não vai na planilha**: em testes e ações é escolhido no painel, uma vez por carga (obrigatório para conferir e gravar), para não gravar no projeto errado por erro de digitação. Pacotes não têm projeto. Analista: por nome, apelido ou ID funcional entre os ativos, ou escolhido no painel.
- **Ajuda**: central com índice, busca (sem acento) e 13 seções; o link "Ajuda" do menu abre a seção da tela atual. As colunas das planilhas na ajuda vêm do próprio código.

## 12. Domínios na Administração (17/12/2026)

- **Tipos de ação, Linguagens e Plataformas** são tabelas de domínio mantidas na Administração do Django (cadastrar, ordenar, inativar). Telas, formulários e modelos de importação usam apenas os itens ativos; o item já gravado num registro continua válido mesmo inativo.
- Item em uso não é excluído (só inativado). O tipo de ação TESTAR não é excluído nem inativado (as regras de teste dependem dele).
- A **linguagem** tem a marca *padrão mainframe* (regra de nome de 3 a 8 caracteres iniciada pela sigla do sistema) e a *plataforma sugerida*. Antes isso estava fixo no código por nome (COBOL, NATURAL, JCL).
- Migrações 0006–0008 convertem os módulos existentes sem perda (texto → chave do domínio); não há retorno (reverso) dessa conversão.

## 13. Ações do projeto e testes de aceitação/integração (17/12/2026)

- O tipo de ação tem **escopo**: *módulo* (módulo obrigatório), *projeto* (nunca tem módulo) ou *módulo opcional* (com ou sem módulo); ação sem módulo exige descrição. Analisar, Parametrizar, Liberar e Acompanhar vêm como módulo opcional; o administrador pode mudar o escopo de qualquer tipo. Ações do projeto não têm a regra de exclusividade por módulo.
- Marcas do tipo: **cria registro de teste** e **mede cobertura**. TESTAR continua o teste unitário (protegido). Vêm de série os tipos do projeto Registrar RDM, Testar aceitação e Testar integração; podem existir várias ações de aceitação/integração por projeto.
- Teste sem cobertura: verde = todos os scripts OK e sem pendência; vermelho = falta script OK ou há pendência; cinza = sem scripts. O relatório PDF usa a mesma regra para "Satisfatório".
- A inspeção continua por módulo. As ações do projeto aparecem num bloco na tela do projeto e na lista de inspeções filtrada por projeto, no relatório PDF (testes e pendências) e na ocupação dos analistas. **Não há bloqueio** do status do projeto ou da inspeção por ação do projeto aberta (a decidir).
- Importação: Ações aceita ação do projeto (módulo vazio); chave de existência = projeto + tipo + descrição.

## 14. Técnica
- Python 3.12+, Django 5.2 LTS, PostgreSQL (SQLite só para avaliação), Bootstrap 5.3 e
  Bootstrap Icons servidos localmente (funciona sem internet na intranet), Waitress como servidor
  e WhiteNoise para os estáticos.
- Os botões são feitos em CSS, imitando as pranchas; os PNG ficam como referência. O logo, o ícone
  e o favicon foram recortados da prancha conceito. **Troque-os pelos arquivos oficiais quando existirem**,
  em `argus/static/argus/img/`.
- Nomes no código em português (sem acentos), seguindo a especificação.
