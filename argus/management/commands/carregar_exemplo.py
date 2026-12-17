"""Carrega dados de demonstração baseados nas linhas da planilha atual.

Serve para conhecer as telas; não rode em produção (use só em banco de avaliação).
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from argus.models import Acao, Analista, Inspecao, Linguagem, Modulo, Pacote, Projeto, Sistema, TipoAcao
from argus.servicos import status as servico


class Command(BaseCommand):
    help = "Carrega dados fictícios de demonstração (somente para avaliação)."

    @transaction.atomic
    def handle(self, *args, **opcoes):
        if Modulo.objects.exists():
            raise CommandError("O banco já tem módulos; a demonstração só roda em banco vazio.")
        usuario = get_user_model().objects.filter(is_superuser=True).first()
        sistemas = {s: Sistema.objects.create(sigla=s, nome=f"Sistema {s}") for s in ("SYS", "MDX", "ALR", "RTX")}
        carlos = Analista.objects.create(nome="Carlos Almeida", cargo="Analista de sistemas", horas_dia=8)
        paulo = Analista.objects.create(nome="Paulo Alencar", cargo="Analista de testes", horas_dia=8)
        luiz = Analista.objects.create(nome="Luiz Araújo Lima", cargo="Analista de sistemas", horas_dia=6)
        andre = Analista.objects.create(nome="André", apelido="Andrezinho", cargo="Programador", horas_dia=8)
        projeto = Projeto.objects.create(titulo="Novo estado de contrato", tipo=Projeto.Tipo.MVP,
                                         numero_identificador="HU-1234", status=Projeto.Status.EM_ANDAMENTO,
                                         data_inicio=timezone.localdate() - timedelta(days=10))
        alterar = TipoAcao.objects.get(codigo="ALTERAR")
        testar = TipoAcao.objects.get(codigo="TESTAR")
        linhas = [
            ("SYS2583", "COBOL", carlos, carlos, (87, 92, 29, 29), "Incluída função pesquisa de parcela em atraso"),
            ("MDX0586", "JCL", paulo, paulo, (88, 100, 6, 6), "Tratar novo código de estado de contrato"),
            ("ALRPS001", "COBOL", luiz, carlos, (90, 90, 8, 8), "Tratar novo código de estado de contrato"),
            ("RTXPC028", "JCL", andre, paulo, (89, 88, 17, 17), "Tratar novo código de estado de contrato"),
        ]
        modulos = {}
        for nome, linguagem, dev, testador, (total, novo, ok, qtd), obs in linhas:
            m = Modulo(nome=nome, linguagem=Linguagem.objects.get(nome=linguagem), titulo=f"Programa {nome}", criado_por=usuario)
            m.full_clean()
            m.save()
            modulos[nome] = m
            a = servico.criar_acao(Acao(projeto=projeto, modulo=m, tipo=alterar, horas_previstas=Decimal("16"),
                                        descricao=obs), usuario)
            servico.alterar_status_acao(a, Acao.Status.EM_ANDAMENTO, usuario, analista=dev)
            servico.alterar_status_acao(a, Acao.Status.CONCLUIDO, usuario, horas=Decimal("14.5"))
            t = servico.criar_acao(Acao(projeto=projeto, modulo=m, tipo=testar, horas_previstas=Decimal("8")), usuario)
            reg = t.registro_teste
            reg.scripts_codificados, reg.scripts_ok = qtd, ok
            reg.cobertura_total, reg.cobertura_nova = Decimal(total), Decimal(novo)
            reg.save()
            servico.alterar_status_teste(reg, reg.Status.INICIADO, usuario, analista=testador)
            Inspecao.objects.create(projeto=projeto, modulo=m, observacao=obs, criado_por=usuario)
        for requisicao, guia, membros in (("8PJP95GJ909025", "ALRPS001", ["SYS2583", "ALRPS001"]),
                                         ("XFJP9DCIG2G0R", "RTXPC028", ["MDX0586", "RTXPC028"])):
            p = Pacote.objects.create(numero_requisicao=requisicao, sistema=sistemas[guia[:3]], modulo_guia=modulos[guia],
                                      data_prevista_implantacao=timezone.localdate() + timedelta(days=7),
                                      horario_previsto_implantacao="22:00", criado_por=usuario)
            p.modulos.set([modulos[n] for n in membros])
            Inspecao.objects.filter(modulo__nome__in=membros).update(pacote=p)
        self.stdout.write(self.style.SUCCESS("Dados de demonstração carregados (4 módulos, 2 pacotes)."))
