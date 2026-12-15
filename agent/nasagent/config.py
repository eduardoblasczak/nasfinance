"""Configuracao do bot, lida de variaveis de ambiente.

Nenhum token mora no codigo nem no repositorio: o servidor recebe tudo pelo
ambiente (arquivo .env fora do git, ou EnvironmentFile do systemd). Faltando
algo obrigatorio, o bot para na partida com a lista do que falta, em vez de
falhar no meio de uma mensagem.
"""

from dataclasses import dataclass

# Lista fechada, como no InvestAgent: so modelos ja medidos no PC entram, e
# nunca um ":cloud", que mandaria os dados para fora de casa.
ALLOWED_MODELS = frozenset({"qwen3.5:9b"})

REQUIRED = (
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ALLOWED_USER_IDS",
    "NASFINANCE_URL",
    "SHORTCUT_TOKEN",
    "OLLAMA_URL",
)


class ConfigError(ValueError):
    """Configuracao ausente ou invalida; a mensagem diz o que corrigir."""


@dataclass(frozen=True)
class Config:
    telegram_token: str
    allowed_user_ids: frozenset
    nasfinance_url: str
    shortcut_token: str
    cf_access_client_id: str | None
    cf_access_client_secret: str | None
    ollama_url: str
    ollama_model: str
    db_path: str
    default_account: str | None
    pc_wake_command: str | None
    pc_status_command: str | None
    pc_shutdown_command: str | None

    def __repr__(self):
        # Evita que um log ou traceback imprima os segredos por acidente.
        return "Config(nasfinance_url=%r, ollama_url=%r, model=%r, users=%d)" % (
            self.nasfinance_url, self.ollama_url, self.ollama_model, len(self.allowed_user_ids))


def load(env):
    """Monta a configuracao a partir de um mapeamento (normalmente os.environ)."""
    def get(name):
        value = env.get(name, "").strip()
        return value or None

    missing = [name for name in REQUIRED if not get(name)]
    if missing:
        raise ConfigError("faltam variaveis de ambiente: " + ", ".join(missing))

    try:
        users = frozenset(int(part) for part in get("TELEGRAM_ALLOWED_USER_IDS").split(",") if part.strip())
    except ValueError:
        raise ConfigError("TELEGRAM_ALLOWED_USER_IDS deve ser uma lista de numeros separados por virgula") from None
    if not users:
        raise ConfigError("TELEGRAM_ALLOWED_USER_IDS esta vazio")

    model = get("OLLAMA_MODEL") or "qwen3.5:9b"
    if model.endswith(":cloud") or model not in ALLOWED_MODELS:
        raise ConfigError("OLLAMA_MODEL fora da lista permitida: %s" % ", ".join(sorted(ALLOWED_MODELS)))

    cf_id, cf_secret = get("CF_ACCESS_CLIENT_ID"), get("CF_ACCESS_CLIENT_SECRET")
    if bool(cf_id) != bool(cf_secret):
        raise ConfigError("CF_ACCESS_CLIENT_ID e CF_ACCESS_CLIENT_SECRET vao juntos")

    for name in ("NASFINANCE_URL", "OLLAMA_URL"):
        if not get(name).startswith(("http://", "https://")):
            raise ConfigError("%s deve comecar com http:// ou https://" % name)

    return Config(
        telegram_token=get("TELEGRAM_BOT_TOKEN"),
        allowed_user_ids=users,
        nasfinance_url=get("NASFINANCE_URL").rstrip("/"),
        shortcut_token=get("SHORTCUT_TOKEN"),
        cf_access_client_id=cf_id,
        cf_access_client_secret=cf_secret,
        ollama_url=get("OLLAMA_URL").rstrip("/"),
        ollama_model=model,
        db_path=get("NASAGENT_DB") or "nasagent.db",
        default_account=get("DEFAULT_ACCOUNT"),
        pc_wake_command=get("PC_WAKE_COMMAND"),
        pc_status_command=get("PC_STATUS_COMMAND"),
        pc_shutdown_command=get("PC_SHUTDOWN_COMMAND"),
    )
