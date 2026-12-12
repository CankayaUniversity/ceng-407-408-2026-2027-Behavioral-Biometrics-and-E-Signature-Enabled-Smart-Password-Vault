package edu.cankaya.vault;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

public final class Portable {
    private static final int MAGIC = 0x41563031;
    public static byte[] transform(boolean seal, byte[] input, byte[] key, UUID owner, long revision)
            throws GeneralSecurityException {
        if (key.length != 32 || revision < 1 || revision > 9007199254740991L ||
            input.length < (seal ? 2 : 34) || input.length > (seal ? 1048544 : 1048576))
            throw new IllegalArgumentException();
        ByteBuffer data = ByteBuffer.wrap(input);
        byte[] iv = new byte[12];
        if (seal) new SecureRandom().nextBytes(iv);
        else {
            if (data.getInt() != MAGIC) throw new IllegalArgumentException();
            data.get(iv);
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(seal ? Cipher.ENCRYPT_MODE : Cipher.DECRYPT_MODE,
                new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, iv));
        cipher.updateAAD(("AV01:" + owner + ":" + revision).getBytes(StandardCharsets.US_ASCII));
        byte[] result = cipher.doFinal(input, data.position(), data.remaining());
        if (!seal) return result;
        return ByteBuffer.allocate(input.length + 32).putInt(MAGIC).put(iv).put(result).array();
    }
}
