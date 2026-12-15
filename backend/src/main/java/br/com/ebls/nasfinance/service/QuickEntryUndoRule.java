package br.com.ebls.nasfinance.service;

import java.time.Duration;
import java.time.OffsetDateTime;

import br.com.ebls.nasfinance.api.error.BusinessException;
import br.com.ebls.nasfinance.domain.TransactionSource;

/**
 * Quando o botao "Desfazer" do bot pode apagar um lancamento.
 * <p>
 * O token do Atalho/bot e estatico e fica num servidor caseiro; se vazar, ele
 * nao pode virar um jeito de apagar o historico inteiro. Por isso a rota de
 * desfazer so alcanca o que o proprio canal criou (origem SHORTCUT) e so por
 * pouco tempo: depois disso o lancamento ja pode ter sido conferido ou ligado
 * a uma duplicata do Pluggy, e apagar passa a ser decisao da interface web.
 */
public final class QuickEntryUndoRule {

    /** Janela em que o desfazer ainda faz sentido como "errei agora". */
    public static final Duration WINDOW = Duration.ofHours(24);

    private QuickEntryUndoRule() {
    }

    /**
     * Lanca excecao quando o desfazer nao e permitido.
     * <p>
     * Origem diferente de SHORTCUT responde 404, e nao 403, para que o token
     * nao sirva nem para descobrir quais ids existem.
     */
    public static void check(long id, TransactionSource source, OffsetDateTime createdAt, OffsetDateTime now) {
        if (source != TransactionSource.SHORTCUT) {
            throw BusinessException.notFound("Lancamento rapido " + id + " nao encontrado");
        }
        if (createdAt == null || createdAt.plus(WINDOW).isBefore(now)) {
            throw BusinessException.conflict(
                    "Lancamento " + id + " tem mais de 24 horas; apague pela interface web");
        }
    }
}
