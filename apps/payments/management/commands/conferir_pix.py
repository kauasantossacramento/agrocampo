"""Confere na operadora os Pix ainda em aberto.

A tela do Pix só consulta enquanto o cliente a deixa aberta. Quem paga pelo
app do banco e fecha o site ficava com o pedido parado em "aguardando
pagamento" — o aviso automático da operadora (webhook) é uma segurança a
mais, não a única. Roda pelo cron a cada 5 minutos.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.payments.models import Pagamento
from apps.payments.services import sincronizar

# Pix da Cielo vale até 2 dias; depois disso não há o que conferir
JANELA = timedelta(hours=48)


class Command(BaseCommand):
    help = "Consulta na operadora os Pix pendentes das últimas 48 horas."

    def handle(self, *args, **opcoes):
        abertos = Pagamento.objects.filter(
            metodo=Pagamento.Metodo.PIX,
            status__in=[Pagamento.Status.PENDENTE, Pagamento.Status.PROCESSANDO],
            criado_em__gte=timezone.now() - JANELA,
        ).exclude(referencia_externa="").select_related("pedido", "provedor")

        pagos = 0
        for pagamento in abertos:
            if sincronizar(pagamento).liquidado:
                pagos += 1
                self.stdout.write(f"[pix] {pagamento.pedido.numero} confirmado")
        if pagos:
            self.stdout.write(f"[pix] {pagos} pagamento(s) confirmado(s)")
