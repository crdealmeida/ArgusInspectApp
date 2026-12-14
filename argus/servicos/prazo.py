"""Cálculo de prazo em dias úteis, descontando fins de semana e feriados cadastrados."""

import math
from datetime import date, timedelta
from decimal import Decimal

from argus.models import Feriado

LIMITE_DIAS = 3660  # trava de segurança: nenhum timebox razoável passa de 10 anos


def e_dia_util(dia, feriados):
    return dia.weekday() < 5 and dia not in feriados


def calcular_fim_previsto(inicio: date, horas: Decimal, horas_dia: int) -> date:
    """Último dia útil necessário para consumir `horas` trabalhando `horas_dia` por dia.

    O dia de início conta como primeiro dia útil (se não for útil, começa no próximo).
    Ex.: 10 h com 8 h/dia iniciando numa segunda termina na terça.
    """
    if not horas_dia:
        raise ValueError("horas_dia deve ser maior que zero")
    dias_necessarios = max(1, math.ceil(Decimal(horas) / Decimal(horas_dia)))
    # Janela folgada (3x os dias + 30) cobre fins de semana e feriados sem consultar dia a dia.
    feriados = set(
        Feriado.objects.filter(data__gte=inicio, data__lte=inicio + timedelta(days=dias_necessarios * 3 + 30))
        .values_list("data", flat=True)
    )
    dia, contados = inicio, 0
    for _ in range(LIMITE_DIAS):
        if e_dia_util(dia, feriados):
            contados += 1
            if contados == dias_necessarios:
                return dia
        dia += timedelta(days=1)
    raise ValueError("Prazo excede o limite de cálculo")
