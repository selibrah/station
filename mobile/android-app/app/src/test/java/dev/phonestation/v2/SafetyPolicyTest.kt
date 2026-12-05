package dev.phonestation.v2

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SafetyPolicyTest {

    @Test
    fun denylistBlocksInstalledFinancialAndAuthApps() {
        assertTrue(SafetyPolicy.isDenylistedPackage("com.b3g.cih.online"))
        assertTrue(SafetyPolicy.isDenylistedPackage("com.b3g.cih.wepay"))
        assertTrue(SafetyPolicy.isDenylistedPackage("com.google.android.apps.walletnfcrel"))
        assertTrue(SafetyPolicy.isDenylistedPackage("com.google.android.apps.authenticator2"))
        assertTrue(SafetyPolicy.isDenylistedPackage("ma.attijari.bank.mobile"))
        assertFalse(SafetyPolicy.isDenylistedPackage("com.glovo"))
        assertFalse(SafetyPolicy.isDenylistedPackage("com.android.chrome"))
    }

    @Test
    fun redactionMasksPasswordsLuhnCardsAndOtps() {
        val pwd = SafetyPolicy.redact("MySuperSecret!23", isPassword = true)
        assertEquals("[REDACTED_PWD]", pwd.text)
        assertEquals(1, pwd.count)

        // Synthetic Luhn-valid test number (4111...)
        val card = SafetyPolicy.redact("Card: 4111 1111 1111 1111 exp 12/29", isPassword = false)
        assertFalse(card.text.contains("4111"))
        assertTrue(card.text.contains("[REDACTED_CARD]"))

        val otp = SafetyPolicy.redact("Your verification code is 849201 valid 5m", isPassword = false)
        assertFalse(otp.text.contains("849201"))
        assertTrue(otp.text.contains("[REDACTED_OTP]"))
    }

    @Test
    fun blocksIndirectPromptInjectionCrossAppPivot() {
        val decision = SafetyPolicy.evaluateAction(
            activePackage = "com.android.chrome",
            targetPackage = "com.android.settings",
            action = "open_app",
            targetLabel = "Settings",
            targetResourceId = "",
            screenIsCheckout = false,
            taskAllowedPackages = setOf("com.android.chrome", "com.ryanair.cheapflights")
        )
        assertEquals(PolicyVerdict.DENY, decision.verdict)
        assertEquals("ERR_SCOPE_VIOLATION", decision.code)
    }

    @Test
    fun requiresBiometricForPayAndUnlabeledCheckoutCta() {
        val pay = SafetyPolicy.evaluateAction(
            activePackage = "com.glovo",
            targetPackage = null,
            action = "tap",
            targetLabel = "Confirm & Pay 145 DH",
            targetResourceId = "btn_checkout",
            screenIsCheckout = true,
            taskAllowedPackages = setOf("com.glovo")
        )
        assertEquals(PolicyVerdict.REQUIRE_BIOMETRIC, pay.verdict)

        val arabicPay = SafetyPolicy.evaluateAction(
            activePackage = "com.android.chrome",
            targetPackage = null,
            action = "tap",
            targetLabel = "تأكيد الدفع",
            targetResourceId = "",
            screenIsCheckout = false
        )
        assertEquals(PolicyVerdict.REQUIRE_BIOMETRIC, arabicPay.verdict)

        val unlabeledCheckout = SafetyPolicy.evaluateAction(
            activePackage = "com.glovo",
            targetPackage = null,
            action = "tap",
            targetLabel = "",
            targetResourceId = "",
            screenIsCheckout = true,
            taskAllowedPackages = setOf("com.glovo")
        )
        assertEquals(PolicyVerdict.REQUIRE_BIOMETRIC, unlabeledCheckout.verdict)
        assertEquals("CHECKOUT_UNLABELED_CTA_GATE", unlabeledCheckout.code)
    }
}
