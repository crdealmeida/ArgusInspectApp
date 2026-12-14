"""Calendário de feriados nacionais e do Distrito Federal (sem pontos facultativos).

Base legal: Leis federais 662/1949, 6.802/1980, 9.093/1995 e 14.759/2023;
no DF, Lei 72/1989 (Fundação de Brasília e Corpus Christi) e Lei Distrital 963/1995
(Dia do Evangélico). Carnaval e Quarta de Cinzas são ponto facultativo e ficam fora.
"""

from datetime import date, timedelta

from argus.models import Feriado

N = Feriado.Abrangencia.NACIONAL
DF = Feriado.Abrangencia.DISTRITAL


def calcular_pascoa(ano: int) -> date:
    """Domingo de Páscoa pelo algoritmo de Meeus/Jones/Butcher (calendário gregoriano)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    dl = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * dl) // 451
    mes = (h + dl - 7 * m + 114) // 31
    dia = ((h + dl - 7 * m + 114) % 31) + 1
    return date(ano, mes, dia)


def feriados_do_ano(ano: int):
    """Lista (data, descrição, abrangência); datas coincidentes são unidas na descrição."""
    pascoa = calcular_pascoa(ano)
    itens = [
        (date(ano, 1, 1), "Confraternização Universal", N),
        (pascoa - timedelta(days=2), "Paixão de Cristo (Sexta-feira Santa)", N),
        (date(ano, 4, 21), "Tiradentes / Fundação de Brasília", N),
        (date(ano, 5, 1), "Dia do Trabalho", N),
        (pascoa + timedelta(days=60), "Corpus Christi (feriado no DF)", DF),
        (date(ano, 9, 7), "Independência do Brasil", N),
        (date(ano, 10, 12), "Nossa Senhora Aparecida", N),
        (date(ano, 11, 2), "Finados", N),
        (date(ano, 11, 15), "Proclamação da República", N),
        (date(ano, 11, 30), "Dia do Evangélico (feriado no DF)", DF),
        (date(ano, 12, 25), "Natal", N),
    ]
    # Consciência Negra é feriado nacional desde a Lei 14.759/2023.
    if ano >= 2024:
        itens.append((date(ano, 11, 20), "Dia Nacional de Zumbi e da Consciência Negra", N))
    return sorted(itens)


def carregar_feriados(ano_inicial: int, ano_final: int) -> int:
    """Grava os feriados no intervalo sem sobrescrever datas editadas manualmente."""
    criados = 0
    for ano in range(ano_inicial, ano_final + 1):
        for data, descricao, abrangencia in feriados_do_ano(ano):
            _, novo = Feriado.objects.get_or_create(data=data, defaults={"descricao": descricao, "abrangencia": abrangencia})
            criados += int(novo)
    return criados
