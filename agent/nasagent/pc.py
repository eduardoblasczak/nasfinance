"""Ligar, consultar e desligar o PC por comandos configuraveis.

O Wake on LAN que ja existe no servidor caseiro nao esta em nenhum
repositorio, entao o bot nao reimplementa nada: ele roda os comandos que o
servidor ja usa, definidos em variaveis de ambiente. Os comandos rodam sem
shell (shlex.split), para que nenhum texto de mensagem vire comando.
"""

import json
import shlex
import subprocess

COMMAND_TIMEOUT = 30


class PcNotConfigured(RuntimeError):
    pass


class PcStatus:
    __slots__ = ("user_session_active", "gpu_busy", "known")

    def __init__(self, user_session_active, gpu_busy, known=True):
        self.user_session_active = user_session_active
        self.gpu_busy = gpu_busy
        self.known = known


# Sem como consultar o PC, o bot supoe que tem alguem usando: assim nunca
# desliga a maquina de ninguem, e ainda consegue usar o modelo.
UNKNOWN = PcStatus(user_session_active=True, gpu_busy=False, known=False)


class CommandPc:
    def __init__(self, wake_command=None, status_command=None, shutdown_command=None, runner=subprocess.run):
        self._wake = wake_command
        self._status = status_command
        self._shutdown = shutdown_command
        self._run = runner

    @property
    def can_wake(self):
        return bool(self._wake)

    @property
    def can_shutdown(self):
        return bool(self._shutdown)

    def wake(self):
        if not self._wake:
            raise PcNotConfigured("PC_WAKE_COMMAND nao configurado")
        self._exec(self._wake)

    def status(self):
        """Le JSON {"user_session_active": bool, "gpu_busy": bool} da saida do comando."""
        if not self._status:
            return UNKNOWN
        try:
            out = self._exec(self._status)
            data = json.loads(out)
            return PcStatus(bool(data["user_session_active"]), bool(data["gpu_busy"]))
        except (RuntimeError, ValueError, KeyError, TypeError):
            return UNKNOWN

    def shutdown(self):
        if not self._shutdown:
            raise PcNotConfigured("PC_SHUTDOWN_COMMAND nao configurado")
        self._exec(self._shutdown)

    def _exec(self, command):
        try:
            done = self._run(shlex.split(command), capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise RuntimeError("comando do PC falhou: %s" % type(err).__name__) from None
        if done.returncode != 0:
            raise RuntimeError("comando do PC saiu com codigo %s" % done.returncode)
        return done.stdout
