"""Politica de energia do PC: quando acordar por Wake on LAN e quando desligar.

O PC e tambem o PC de jogo e de estudo. A regra que nao se negocia: o agente so desliga um PC
que ele mesmo ligou. Se o Eduardo ligou o PC, ou entrou nele depois que o agente ligou, o PC e
dele e o agente apenas descarrega o modelo da GPU ao terminar.

Funcoes puras, sem rede nem sistema operacional, para serem testadas sozinhas. Quem le o estado
(sessao do Windows, uso da GPU, fila) e quem executa (pacote magico, `shutdown /s`) fica fora daqui.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum


class Action(Enum):
    NOTHING = "nothing"
    WAKE = "wake"  # servidor manda o pacote magico
    UNLOAD_MODEL = "unload_model"  # libera a VRAM, PC continua ligado
    SHUTDOWN = "shutdown"  # desliga o PC (com aviso de 60 s na tela)


@dataclass(frozen=True)
class PcState:
    online: bool
    woken_by_agent: bool  # o servidor mandou o pacote e o PC subiu sem ninguem pedir
    user_session_active: bool  # alguem entrou no Windows depois do boot
    gpu_busy: bool  # jogo ou outro programa ocupando a GPU
    queue_empty: bool  # nada pendente na fila do servidor
    last_job_finished_at: datetime | None


# Espera depois do ultimo trabalho antes de desligar: uma segunda mensagem costuma chegar logo
# depois da primeira ("ah, e mais 12 de estacionamento"), e um novo boot custaria ~3 min.
IDLE_BEFORE_SHUTDOWN = timedelta(minutes=10)

# Quanto tempo esperar o PC aparecer depois do pacote antes de avisar no Telegram que nao subiu.
WAKE_TIMEOUT = timedelta(minutes=5)


def on_new_job(state: PcState) -> Action:
    """Chegou uma mensagem que precisa do modelo."""
    if not state.online:
        return Action.WAKE
    # PC ligado: o bot chama o Ollama na proxima volta do loop. Se a GPU esta ocupada, o trabalho
    # espera na fila (ver `can_load_model`), nunca disputa a VRAM com um jogo.
    return Action.NOTHING


def can_load_model(state: PcState) -> bool:
    """O modelo de ~6,6 GB nao cabe na RTX 3050 de 8 GB junto com um jogo."""
    return state.online and not state.gpu_busy


def after_job(state: PcState, now: datetime) -> Action:
    """Decide o que fazer com o PC quando a fila fica vazia."""
    if not state.online or not state.queue_empty:
        return Action.NOTHING
    if state.last_job_finished_at is None or now - state.last_job_finished_at < IDLE_BEFORE_SHUTDOWN:
        return Action.NOTHING
    if state.woken_by_agent and not state.user_session_active:
        return Action.SHUTDOWN
    return Action.UNLOAD_MODEL
