package br.com.ebls.nasfinance.service;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.time.OffsetDateTime;
import java.time.ZoneOffset;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import br.com.ebls.nasfinance.api.error.BusinessException;
import br.com.ebls.nasfinance.domain.TransactionSource;

/**
 * O desfazer do bot nao pode virar uma borracha para o historico: so apaga o
 * que o canal rapido criou, e so nas primeiras 24 horas.
 */
class QuickEntryUndoRuleTest {

    private static final OffsetDateTime NOW = OffsetDateTime.of(2026, 12, 15, 12, 0, 0, 0, ZoneOffset.ofHours(-3));

    @Test
    @DisplayName("lancamento rapido recente pode ser desfeito")
    void recentShortcut() {
        assertDoesNotThrow(() -> QuickEntryUndoRule.check(1, TransactionSource.SHORTCUT, NOW.minusMinutes(2), NOW));
    }

    @Test
    @DisplayName("exatamente 24 horas ainda vale")
    void edgeOfWindow() {
        assertDoesNotThrow(() -> QuickEntryUndoRule.check(1, TransactionSource.SHORTCUT, NOW.minusHours(24), NOW));
    }

    @Test
    @DisplayName("mais de 24 horas responde 409")
    void tooOld() {
        BusinessException e = assertThrows(BusinessException.class,
                () -> QuickEntryUndoRule.check(1, TransactionSource.SHORTCUT, NOW.minusHours(24).minusSeconds(1), NOW));
        assertEquals(409, e.getStatus());
    }

    @Test
    @DisplayName("lancamento manual responde 404, sem revelar que existe")
    void manualIsHidden() {
        BusinessException e = assertThrows(BusinessException.class,
                () -> QuickEntryUndoRule.check(1, TransactionSource.MANUAL, NOW.minusMinutes(1), NOW));
        assertEquals(404, e.getStatus());
    }

    @Test
    @DisplayName("sem data de criacao nao arrisca apagar")
    void missingCreatedAt() {
        BusinessException e = assertThrows(BusinessException.class,
                () -> QuickEntryUndoRule.check(1, TransactionSource.SHORTCUT, null, NOW));
        assertEquals(409, e.getStatus());
    }
}
