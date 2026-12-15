"""O bot do Telegram: recebe a mensagem, lanca no nasFinance e cuida do PC.

Roda no servidor caseiro. Mensagem simples e lancada na hora pelo caminho
rapido (regras); so o que as regras nao decidem vai para a fila da IA, que
espera o PC ligar. Toda dependencia entra pelo construtor, para que os testes
rodem sem rede, sem Telegram e sem PC.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

from . import fastpath, power
from .fastpath import NEEDS_ACCOUNT, Proposal
from .insights import brl
from .llm import OllamaError, Question
from .nasfinance import NasFinanceError
from .web import TransportError

HELP = ("Me mande um gasto ou uma entrada, por exemplo:\n"
        "• gastei 50 no mercado nubank\n"
        "• recebi 1.500 de salário na conta corrente\n"
        "Lanço na hora e mando um botão para desfazer.")

QUEUED = "Essa eu preciso da IA do PC para entender. Já está na fila."
WAKING = "O PC estava desligado: mandei ligar e aviso quando lançar (uns 3 minutos)."
CANT_WAKE = "O PC está desligado e eu não sei ligá-lo daqui. A mensagem fica na fila até ele ligar."
WAKE_FAILED = "O PC não ligou depois de 5 minutos. Suas mensagens continuam na fila; tento de novo na próxima."
GPU_BUSY = "A placa de vídeo está ocupada agora, então a mensagem espera na fila até ela liberar."
QUESTIONS_LATER = "Por enquanto eu só lanço. Perguntas sobre os gastos vêm na próxima etapa."
SERVER_DOWN = "Não consegui falar com o nasFinance agora. Tente de novo em instantes."
AUDIO_LATER = "Áudio ainda não: por enquanto mande o gasto em texto."


def utc_now():
    return datetime.now(timezone.utc)


class Bot:
    def __init__(self, telegram, nasfinance, ollama, pc, store, *, allowed_user_ids,
                 default_account=None, clock=utc_now):
        self.tg = telegram
        self.nf = nasfinance
        self.ollama = ollama
        self.pc = pc
        self.store = store
        self.allowed = frozenset(allowed_user_ids)
        self.default_account = default_account
        self.clock = clock

    # ------------------------------------------------------------------
    # Atualizacoes do Telegram
    # ------------------------------------------------------------------
    def handle_update(self, update):
        if "callback_query" in update:
            self._handle_callback(update["callback_query"])
        elif "message" in update:
            self._handle_message(update["message"])

    def _handle_message(self, msg):
        # Lista fechada de ids: o bot e publico no Telegram, mas so o dono lanca.
        # Quem nao esta na lista nao recebe nem resposta, para nao confirmar que o bot existe.
        if msg.get("from", {}).get("id") not in self.allowed:
            return
        chat_id = msg["chat"]["id"]
        if "voice" in msg or "audio" in msg:
            self.tg.send_message(chat_id, AUDIO_LATER)
            return
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if text.startswith("/"):
            self.tg.send_message(chat_id, HELP)
            return

        # A data do lancamento e a do envio, nao a do processamento: a mensagem
        # pode esperar o PC ligar e virar o dia na fila.
        sent_at = datetime.fromtimestamp(msg["date"], timezone.utc)
        try:
            options = self.nf.options()
        except (NasFinanceError, TransportError):
            self.tg.send_message(chat_id, SERVER_DOWN)
            return

        result = fastpath.resolve(text, sent_at, options, default_account=self.default_account)
        if isinstance(result, Proposal):
            self._post(chat_id, result)
        elif result.reason == NEEDS_ACCOUNT and result.partial is not None:
            self._ask_account(chat_id, result.partial, options)
        else:
            self.store.enqueue(chat_id, text, sent_at)
            self.tg.send_message(chat_id, QUEUED)
            self._wake_if_needed(chat_id)

    def _handle_callback(self, cb):
        if cb.get("from", {}).get("id") not in self.allowed:
            self.tg.answer_callback(cb["id"])
            return
        msg = cb.get("message") or {}
        chat_id = msg.get("chat", {}).get("id")
        message_id = msg.get("message_id")
        kind, _, rest = (cb.get("data") or "").partition(":")

        if kind == "undo":
            self._undo(cb["id"], chat_id, message_id, rest)
        elif kind == "acct":
            token, _, index = rest.partition(":")
            payload = self.store.take_choice(token, chat_id)
            if payload is None or not index.isdigit() or int(index) >= len(payload["accounts"]):
                self.tg.answer_callback(cb["id"], "Essa pergunta já foi respondida.")
                return
            self.tg.answer_callback(cb["id"])
            proposal = _proposal_from(payload, payload["accounts"][int(index)])
            self._post(chat_id, proposal, edit_message_id=message_id)
        elif kind == "cancel":
            self.store.take_choice(rest, chat_id)
            self.tg.answer_callback(cb["id"])
            self.tg.edit_message(chat_id, message_id, "Cancelado, nada foi lançado.")
        else:
            self.tg.answer_callback(cb["id"])

    # ------------------------------------------------------------------
    # Lancar, desfazer, perguntar a conta
    # ------------------------------------------------------------------
    def _post(self, chat_id, proposal, edit_message_id=None):
        try:
            entry = self.nf.quick_entry(proposal.to_quick_entry())
        except NasFinanceError as err:
            text = "O nasFinance recusou o lançamento: %s" % err.message
            buttons = None
        except TransportError:
            text, buttons = SERVER_DOWN, None
        else:
            text = confirmation(entry)
            buttons = [[("Desfazer", "undo:%d" % entry.id)]]
        if edit_message_id is not None:
            self.tg.edit_message(chat_id, edit_message_id, text, buttons)
        else:
            self.tg.send_message(chat_id, text, buttons)

    def _undo(self, callback_id, chat_id, message_id, raw_id):
        if not raw_id.isdigit():
            self.tg.answer_callback(callback_id)
            return
        try:
            self.nf.undo(int(raw_id))
        except NasFinanceError as err:
            reason = ("Passou de 24 horas; apague pela interface web." if err.status == 409
                      else "Esse lançamento não existe mais.")
            self.tg.answer_callback(callback_id, reason)
            return
        except TransportError:
            self.tg.answer_callback(callback_id, SERVER_DOWN)
            return
        self.tg.answer_callback(callback_id)
        self.tg.edit_message(chat_id, message_id, "Desfeito, o lançamento foi apagado.")

    def _ask_account(self, chat_id, partial, options):
        accounts = list(options.accounts)
        payload = {
            "amount": str(partial.amount),
            "flow": partial.flow,
            "category": partial.category,
            "occurred_on": partial.occurred_on.isoformat(),
            "description": partial.description,
            "accounts": accounts,
        }
        token = self.store.save_choice(chat_id, payload, self.clock())
        # Botoes em pares para caber na tela do celular.
        buttons = [[(name, "acct:%s:%d" % (token, i)) for i, name in list(enumerate(accounts))[j:j + 2]]
                   for j in range(0, len(accounts), 2)]
        buttons.append([("Cancelar", "cancel:%s" % token)])
        what = brl(partial.amount) + (" em %s" % partial.category if partial.category else "")
        self.tg.send_message(chat_id, "Qual conta? %s" % what, buttons)

    # ------------------------------------------------------------------
    # Fila da IA e energia do PC
    # ------------------------------------------------------------------
    def _wake_if_needed(self, chat_id):
        if self.ollama.is_up():
            return
        if self.store.get("woke_at"):
            return  # ja mandou ligar; o aviso saiu na primeira mensagem
        if not self.pc.can_wake:
            self.tg.send_message(chat_id, CANT_WAKE)
            return
        try:
            self.pc.wake()
        except RuntimeError:
            self.tg.send_message(chat_id, CANT_WAKE)
            return
        now = self.clock()
        self.store.put("woken_by_agent", "1")
        self.store.put("woke_at", now.isoformat())
        self.tg.send_message(chat_id, WAKING)

    def tick(self):
        """Chamado a cada volta do loop: processa a fila e decide o que fazer com o PC."""
        now = self.clock()
        online = self.ollama.is_up()
        jobs = self.store.pending_jobs()

        if jobs and not online:
            self._check_wake_timeout(jobs, now)
            return
        if not online:
            # PC desligado e nada na fila: esquece de quem foi o ultimo boot.
            for key in ("woken_by_agent", "woke_at", "model_loaded", "last_job_finished_at"):
                self.store.put(key, None)
            return

        self.store.put("woke_at", None)
        status = self.pc.status()
        if jobs:
            if status.gpu_busy:
                self._notify_once("gpu_busy_notified", {j.chat_id for j in jobs}, GPU_BUSY)
                return
            self.store.put("gpu_busy_notified", None)
            for job in jobs:
                self._run_job(job)
            self.store.put("last_job_finished_at", self.clock().isoformat())
            return

        finished = self.store.get("last_job_finished_at")
        state = power.PcState(
            online=True,
            woken_by_agent=self.store.get("woken_by_agent") == "1",
            user_session_active=status.user_session_active,
            gpu_busy=status.gpu_busy,
            queue_empty=True,
            last_job_finished_at=datetime.fromisoformat(finished) if finished else None,
        )
        action = power.after_job(state, now)
        if action == power.Action.SHUTDOWN and self.pc.can_shutdown:
            try:
                self.pc.shutdown()
            except RuntimeError:
                return
            for key in ("woken_by_agent", "model_loaded", "last_job_finished_at"):
                self.store.put(key, None)
        elif action in (power.Action.UNLOAD_MODEL, power.Action.SHUTDOWN) and self.store.get("model_loaded"):
            try:
                self.ollama.unload()
            except TransportError:
                return
            self.store.put("model_loaded", None)

    def _run_job(self, job):
        try:
            options = self.nf.options()
            self.store.put("model_loaded", "1")
            result = self.ollama.interpret(job.text, job.sent_at, options, default_account=self.default_account)
        except (OllamaError, TransportError, NasFinanceError):
            if self.store.fail_attempt(job.id):
                self.tg.send_message(job.chat_id, "Não consegui processar “%s”. Pode mandar de novo com valor e conta?"
                                     % job.text[:80])
            return
        self.store.finish_job(job.id)
        if isinstance(result, Proposal):
            self._post(job.chat_id, result)
        elif isinstance(result, Question):
            self.tg.send_message(job.chat_id, QUESTIONS_LATER)
        elif result.reason == NEEDS_ACCOUNT and result.partial is not None:
            self._ask_account(job.chat_id, result.partial, options)
        else:
            self.tg.send_message(job.chat_id, "Não lancei “%s”: %s. Pode reescrever? Ex.: gastei 50 no mercado nubank"
                                 % (job.text[:80], result.reason))

    def _check_wake_timeout(self, jobs, now):
        woke_at = self.store.get("woke_at")
        if woke_at and now - datetime.fromisoformat(woke_at) > power.WAKE_TIMEOUT:
            self.store.put("woke_at", None)
            for chat_id in sorted({j.chat_id for j in jobs}):
                self.tg.send_message(chat_id, WAKE_FAILED)

    def _notify_once(self, key, chat_ids, text):
        if self.store.get(key):
            return
        self.store.put(key, "1")
        for chat_id in sorted(chat_ids):
            self.tg.send_message(chat_id, text)


def confirmation(entry):
    """Lançado: R$ 50,00 em Mercado, conta Nubank, dia 15/12."""
    verb = "Entrada" if entry.flow == fastpath.INCOME else "Lançado"
    parts = ["%s: %s" % (verb, brl(entry.amount))]
    if entry.category:
        parts[0] += " em %s" % entry.category
    if entry.account:
        parts.append("conta %s" % entry.account)
    if entry.occurred_on:
        day = date.fromisoformat(entry.occurred_on).strftime("%d/%m")
        parts.append("dia %s" % day)
    return ", ".join(parts) + "."


def _proposal_from(payload, account):
    return Proposal(
        amount=Decimal(payload["amount"]),
        flow=payload["flow"],
        account=account,
        category=payload["category"],
        occurred_on=date.fromisoformat(payload["occurred_on"]),
        description=payload["description"],
    )
