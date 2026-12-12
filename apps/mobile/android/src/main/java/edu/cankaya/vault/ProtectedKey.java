package edu.cankaya.vault;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.hardware.biometrics.BiometricPrompt;
import java.security.KeyStore;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.spec.GCMParameterSpec;

// Supply the returned object to BiometricPrompt.authenticate. Only use the
// cipher returned by onAuthenticationSucceeded. Persist IV + wrapped bytes.
final class ProtectedKey {
    static BiometricPrompt.CryptoObject prepare(UUID owner, byte[] iv) throws Exception {
        String alias = "av01." + owner;
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias(alias)) {
            if (iv != null) throw new IllegalStateException("Re-enroll transfer key");
            KeyGenerator generator = KeyGenerator.getInstance("AES", "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(alias,
                    KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes("GCM").setEncryptionPaddings("NoPadding").setKeySize(256)
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
                .setInvalidatedByBiometricEnrollment(true).build());
            generator.generateKey();
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        if (iv == null) cipher.init(Cipher.ENCRYPT_MODE, store.getKey(alias, null));
        else cipher.init(Cipher.DECRYPT_MODE, store.getKey(alias, null), new GCMParameterSpec(128, iv));
        return new BiometricPrompt.CryptoObject(cipher);
    }
}
