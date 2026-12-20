package fr.hover.app;

import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;

/** Petit mot glissé dans l'APK par la page du QR code (static/pair.html) : adresse du PC et code d'association, pour ne rien avoir à saisir.
 *  Il est dans le bloc de signature, à la place du remplissage : Android l'ignore, et la signature de l'application reste valable. */
final class Gift {
    private static final int ID = 0x484F5652, MAX = 1 << 20;   // « HOVR »

    private Gift() { }

    /** Le texte trouvé (« c=…&h=…&n=…&t=… »), ou null. */
    static String read(String apk) {
        try (RandomAccessFile f = new RandomAccessFile(apk, "r")) {
            ByteBuffer end = bytes(f, f.length() - 22, 22);
            if (end.getInt(0) != 0x06054b50) return null;
            long directory = end.getInt(16) & 0xffffffffL;
            long size = bytes(f, directory - 24, 8).getLong(0) - 24;   // sans la taille de fin ni la marque
            if (size <= 0 || size > MAX) return null;
            ByteBuffer pairs = bytes(f, directory - 24 - size, (int) size);
            while (pairs.remaining() >= 12) {
                long n = pairs.getLong();
                if (n < 4 || n > pairs.remaining()) return null;
                int id = pairs.getInt();
                byte[] value = new byte[(int) n - 4];
                pairs.get(value);
                if (id == ID) return new String(value, StandardCharsets.UTF_8);
            }
        } catch (IOException | RuntimeException e) {
            // pas de mot lisible : on passera par le QR code
        }
        return null;
    }

    private static ByteBuffer bytes(RandomAccessFile f, long at, int n) throws IOException {
        byte[] b = new byte[n];
        f.seek(at);
        f.readFully(b);
        return ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN);
    }
}
