"""Máquinas de status do Argus.

Toda troca de status passa por aqui para garantir as regras (justificativa,
apontamento de horas, timebox) e gravar o histórico numa única transação.
"""

from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from argus.models import (
    MEIA_HORA, Acao, Apontamento, HistoricoStatus, Inspecao, Pacote, RegistroTeste, validar_multiplo_meia_hora,
)
from argus.servicos.prazo import calcular_fim_previsto

A = Acao.Status
T = RegistroTeste.Status

TRANSICOES_ACAO = {
    A.PENDENTE: {A.EM_ANDAMENTO, A.CANCELADO, A.INVALIDADO},
    A.EM_ANDAMENTO: {A.CONCLUIDO, A.BLOQUEADO, A.SUSPENSO, A.CANCELADO, A.INVALIDADO},
    A.BLOQUEADO: {A.EM_ANDAMENTO, A.SUSPENSO, A.CANCELADO},
    A.SUSPENSO: {A.EM_ANDAMENTO, A.PENDENTE, A.CANCELADO},
    A.CONCLUIDO: {A.EM_ANDAMENTO},  # reabertura
    A.CANCELADO: set(),
    A.INVALIDADO: set(),
}
# Justificativa obrigatória: tudo que interrompe, encerra sem sucesso ou reabre.
ACAO_EXIGE_JUSTIFICATIVA = {A.BLOQUEADO, A.SUSPENSO, A.CANCELADO, A.INVALIDADO}
# Momentos em que o analista declara as horas gastas desde o último apontamento.
ACAO_EXIGE_HORAS = {A.CONCLUIDO, A.BLOQUEADO, A.SUSPENSO}

TRANSICOES_TESTE = {
    T.INCLUIDO: {T.INICIADO, T.CANCELADO},
    T.INICIADO: {T.EM_ANDAMENTO, T.SUSPENSO, T.CONCLUIDO, T.CANCELADO},
    T.EM_ANDAMENTO: {T.SUSPENSO, T.CONCLUIDO, T.CANCELADO},
    T.SUSPENSO: {T.EM_ANDAMENTO, T.CANCELADO},
    T.CONCLUIDO: {T.EM_ANDAMENTO},
    T.CANCELADO: set(),
}
TESTE_EXIGE_JUSTIFICATIVA = {T.SUSPENSO, T.CANCELADO}

TRANSICOES_PACOTE = {
    Pacote.Status.PENDENTE: {Pacote.Status.IMPLANTADO, Pacote.Status.CANCELADO},
    Pacote.Status.IMPLANTADO: {Pacote.Status.PENDENTE},
    Pacote.Status.CANCELADO: {Pacote.Status.PENDENTE},
}


def registrar_historico(objeto, anterior, novo, usuario, justificativa=""):
    HistoricoStatus.objects.create(
        tipo_conteudo=ContentType.objects.get_for_model(objeto, for_concrete_model=True),
        objeto_id=objeto.pk, status_anterior=anterior or "", status_novo=novo,
        justificativa=justificativa or "", usuario=usuario,
    )


def _exigir(condicao, mensagem):
    if not condicao:
        raise ValidationError(mensagem)


# ---------------------------------------------------------------- ação


def destinos_acao(acao):
    return TRANSICOES_ACAO.get(acao.status, set())


def _abrir_timebox(acao, analista):
    """Inicia (ou reinicia) o timebox com o saldo de horas: as já gastas continuam somadas."""
    acao.analista = analista
    acao.horas_dia_analista = analista.horas_dia
    acao.data_inicio = timezone.now()
    saldo = acao.saldo_horas if acao.saldo_horas > 0 else MEIA_HORA
    acao.data_fim_prevista = calcular_fim_previsto(timezone.localdate(), saldo, analista.horas_dia)


@transaction.atomic
def alterar_status_acao(acao, novo, usuario, justificativa="", horas=None, analista=None):
    """Aplica a transição `novo` à ação, validando as regras de negócio."""
    acao = Acao.objects.select_for_update().get(pk=acao.pk)
    anterior = acao.status
    _exigir(novo in destinos_acao(acao), f"Não é possível passar de {acao.get_status_display()} para {A(novo).label}.")
    justificativa = (justificativa or "").strip()
    if novo in ACAO_EXIGE_JUSTIFICATIVA or (anterior == A.CONCLUIDO and novo == A.EM_ANDAMENTO):
        _exigir(justificativa, "Informe a justificativa para esta mudança de status.")

    if horas not in (None, ""):
        horas = Decimal(str(horas))
        validar_multiplo_meia_hora(horas)
    else:
        horas = None
    if novo in ACAO_EXIGE_HORAS:
        _exigir(horas is not None, "Informe as horas gastas (múltiplos de 0,5; use 0 se não houve trabalho).")
    if novo == A.SUSPENSO:
        _exigir(horas and horas >= MEIA_HORA, "Na suspensão informe ao menos 0,5 h gasta.")

    # Apontamento é do analista que estava com a ação, antes de qualquer troca.
    if horas:
        _exigir(acao.analista_id, "A ação não tem analista para receber o apontamento de horas.")
        Apontamento.objects.create(acao=acao, analista=acao.analista, horas=horas, evento=novo,
                                   observacao=justificativa[:255], registrado_por=usuario)

    if novo == A.EM_ANDAMENTO:
        if anterior == A.BLOQUEADO:
            # Bloqueio reserva a ação: só o mesmo analista retoma, mantendo o timebox.
            _exigir(analista is None or analista.pk == acao.analista_id,
                    "Ação bloqueada só pode ser retomada pelo mesmo analista.")
        else:
            responsavel = analista or acao.analista
            _exigir(responsavel is not None, "Informe o analista que vai executar a ação.")
            _exigir(responsavel.ativo, "O analista está inativo.")
            # A exclusividade vale por módulo; ações do projeto (sem módulo) podem andar em paralelo.
            conflito = (Acao.objects.filter(modulo_id=acao.modulo_id, status__in=[A.EM_ANDAMENTO, A.BLOQUEADO]).exclude(pk=acao.pk).first()
                        if acao.modulo_id else None)
            _exigir(conflito is None, f"O módulo já está com outra ação em andamento/bloqueada (#{conflito.pk if conflito else ''}).")
            _abrir_timebox(acao, responsavel)
    elif novo == A.PENDENTE:
        # Volta à fila: zera o timebox; as horas apontadas continuam valendo.
        acao.analista = None
        acao.horas_dia_analista = None
        acao.data_inicio = None
        acao.data_fim_prevista = None
    elif novo == A.SUSPENSO and analista is not None:
        acao.analista = analista

    acao.status = novo
    acao.data_conclusao = timezone.now() if novo == A.CONCLUIDO else None
    acao.save()
    registrar_historico(acao, anterior, novo, usuario, justificativa)
    return acao


def recalcular_prazo_se_ativa(acao):
    """Após editar horas previstas, ajusta o fim previsto do timebox em curso."""
    if acao.status == A.EM_ANDAMENTO and acao.horas_dia_analista and acao.data_inicio:
        saldo = acao.saldo_horas if acao.saldo_horas > 0 else MEIA_HORA
        acao.data_fim_prevista = calcular_fim_previsto(timezone.localtime(acao.data_inicio).date(), saldo, acao.horas_dia_analista)
        acao.save(update_fields=["data_fim_prevista", "atualizado_em"])


@transaction.atomic
def criar_acao(acao, usuario):
    """Grava a ação nova e, se o tipo registra teste, cria o registro de teste vinculado."""
    acao.criado_por = usuario
    acao.save()
    registrar_historico(acao, "", acao.status, usuario, "Inclusão")
    sincronizar_registro_teste(acao, usuario)
    return acao


def sincronizar_registro_teste(acao, usuario=None):
    """Mantém o 1:1 entre a ação de teste e o registro de teste quando o tipo muda (só enquanto pendente)."""
    existente = RegistroTeste.objects.filter(acao=acao).first()
    if acao.tipo.registra_teste:
        if existente is None:
            teste = RegistroTeste.objects.create(acao=acao, horas_planejadas=acao.horas_previstas, criado_por=usuario)
            registrar_historico(teste, "", teste.status, usuario, f"Criado com a ação {acao.tipo.nome}")
    elif existente is not None and existente.status == T.INCLUIDO:
        existente.delete()


# ---------------------------------------------------------------- teste


def destinos_teste(teste):
    return TRANSICOES_TESTE.get(teste.status, set())


@transaction.atomic
def alterar_status_teste(teste, novo, usuario, justificativa="", analista=None, data_inicio=None, data_finalizacao=None):
    teste = RegistroTeste.objects.select_for_update().get(pk=teste.pk)
    anterior = teste.status
    _exigir(novo in destinos_teste(teste), f"Não é possível passar de {teste.get_status_display()} para {T(novo).label}.")
    justificativa = (justificativa or "").strip()
    if novo in TESTE_EXIGE_JUSTIFICATIVA:
        _exigir(justificativa, "Informe a justificativa para suspender ou cancelar o teste.")
    if analista is not None:
        teste.analista = analista
    elif teste.analista_id is None and teste.acao.analista_id:
        teste.analista = teste.acao.analista
    if novo == T.INICIADO:
        teste.data_inicio = data_inicio or teste.data_inicio or timezone.localdate()
    if novo == T.CONCLUIDO:
        teste.data_finalizacao = data_finalizacao or teste.data_finalizacao or timezone.localdate()
    elif anterior == T.CONCLUIDO:
        teste.data_finalizacao = None
    teste.status = novo
    teste.full_clean()
    teste.save()
    registrar_historico(teste, anterior, novo, usuario, justificativa)
    return teste


# ---------------------------------------------------------------- projeto, pacote e inspeção


@transaction.atomic
def alterar_status_projeto(projeto, novo, usuario, justificativa="", data_implantacao=None):
    from argus.models import Projeto

    anterior = projeto.status
    _exigir(novo != anterior, "Escolha um status diferente do atual.")
    if novo in (Projeto.Status.SUSPENSO, Projeto.Status.CANCELADO):
        _exigir((justificativa or "").strip(), "Informe a justificativa para suspender ou cancelar o projeto.")
    if data_implantacao:
        projeto.data_implantacao = data_implantacao
    projeto.status = novo
    projeto.full_clean()
    projeto.save()
    registrar_historico(projeto, anterior, novo, usuario, justificativa)
    return projeto


@transaction.atomic
def alterar_status_pacote(pacote, novo, usuario, justificativa=""):
    anterior = pacote.status
    _exigir(novo in TRANSICOES_PACOTE.get(anterior, set()), "Mudança de status não permitida para o pacote.")
    if novo == Pacote.Status.CANCELADO:
        _exigir((justificativa or "").strip(), "Informe a justificativa do cancelamento.")
    pacote.status = novo
    pacote.save(update_fields=["status", "atualizado_em"])
    registrar_historico(pacote, anterior, novo, usuario, justificativa)
    return pacote


@transaction.atomic
def alterar_status_inspecao(inspecao, novo, usuario, justificativa=""):
    """Revisão da inspeção: qualquer status é permitido, sempre registrado no histórico."""
    anterior = inspecao.status
    _exigir(novo != anterior, "Escolha um status diferente do atual.")
    _exigir(novo in Inspecao.Status.values, "Status inválido.")
    if novo in Inspecao.STATUS_EXIGEM_PACOTE:
        _exigir(inspecao.pacote_id, "Vincule um pacote antes de enviar ao comitê CCM ou marcar como implantado.")
    # Retroceder no fluxo exige explicar o motivo.
    ordem = list(Inspecao.Status.values)
    if ordem.index(novo) < ordem.index(anterior):
        _exigir((justificativa or "").strip(), "Informe a justificativa para retroceder o status.")
    inspecao.status = novo
    inspecao.save(update_fields=["status", "atualizado_em"])
    registrar_historico(inspecao, anterior, novo, usuario, justificativa)
    return inspecao
